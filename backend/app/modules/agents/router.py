"""FastAPI router for agent endpoints.

POST /agents/projects/{id}/generate/stream  — SSE endpoint for discovery generation
GET  /agents/configs                         — Get agent configs (with defaults)
PUT  /agents/configs/{slot_key}              — Save agent config for a slot
"""

import asyncio
import concurrent.futures
import json
import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.core.limiter import rate_limit
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for
from app.modules.agents.common.document_language import DOCUMENT_PHASES
from app.modules.agents.config_service import DEFAULT_RUBRICS, AgentConfigService
from app.modules.agents.design_generation import DESIGN_TIMEOUT_SECONDS
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.schemas import (
    AgentConfigRequest,
    AgentConfigsResponse,
    ChatRequest,
    GenerateRequest,
)
from app.modules.agents.service import (
    PhaseExecutionContext,
    get_chat_history_from_db,
    run_design_agent,
    run_design_chat_agent,
    run_discovery_agent,
    run_discovery_chat_agent,
    run_overview_agent,
    run_overview_chat_agent,
    run_requirements_agent,
    run_requirements_chat_agent,
    run_roadmap_agent,
    run_roadmap_chat_agent,
    run_specs_agent,
    run_specs_chat_agent,
    run_tasks_agent,
    save_chat_message_to_db,
    stream_chat_agent,
    update_chat_message_proposal_status,
)
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.guards import assert_project_owner, get_authorized_project

logger = logging.getLogger(__name__)


class UpdateMessageStatusRequest(BaseModel):
    status: str

router = APIRouter(prefix="/agents", tags=["agents"])


def _assert_phase_writable(
    access_token: str, project_id: str, doc_key: str, spec_id: str | None
) -> None:
    """Guard de integridad codegen antes de arrancar una fase de generación.

    Con un run de codegen activo en el proyecto: fases globales (brief/roadmap/specs/
    steering) bloqueadas; fases de spec bloqueadas si la spec está implementada, en
    curso o es upstream de la que se genera. Specs no generadas → permitido.

    Además (CODEGEN_STRICT_SPEC_ORDER=true, default): las fases de una spec solo pueden
    generarse cuando TODAS las specs anteriores están terminadas (spec-por-spec).
    """
    from app.modules.codegen.lock import CodegenLock, LockedError
    from app.modules.codegen.service import CodegenService

    try:
        lock = CodegenLock(access_token, project_id)
        lock.assert_doc_writable(doc_key, spec_id, CodegenService.get_active_generation(project_id))
        if spec_id:
            lock.assert_phase_order(spec_id)
    except LockedError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc


# ── SSE: Generate Discovery ─────────────────────────────────────


@router.post("/projects/{project_id}/generate/stream")
@rate_limit("10/minute")
async def generate_discovery_stream(
    project_id: str,
    request: Request,
    body: GenerateRequest | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    """SSE endpoint that streams rubric evaluations in real time during
    generation. Routes to discovery or specs agent based on doc_key."""

    doc_key = body.doc_key if body else "brief"

    if doc_key == "code":
        raise HTTPException(
            status_code=400,
            detail="La fase Code usa el endpoint de codegen: POST /codegen/projects/{project_id}/generate/stream",
        )

    # Guard de integridad codegen: mientras haya un run activo en el proyecto,
    # las fases globales se bloquean; las de spec solo si está implementada/en
    # curso/es upstream. Fases de specs no generadas siguen permitidas.
    await asyncio.to_thread(
        _assert_phase_writable,
        current_user.access_token,
        project_id,
        doc_key,
        body.spec_id if body else None,
    )

    # Load user config without blocking the event loop
    keys = await asyncio.to_thread(
        ApiKeysService().get_keys, current_user.access_token, current_user.id
    )
    configs = await asyncio.to_thread(
        AgentConfigService().get_or_default,
        current_user.access_token,
        current_user.id,
        project_id,
    )

    # Choose agent function and config
    if doc_key == "roadmap":
        run_agent = run_roadmap_agent
        slot_config = configs.get("roadmap.creator", {})
    elif doc_key == "specs":
        run_agent = run_specs_agent
        slot_config = configs.get("specs.creator", {})
    elif doc_key == "overview":
        run_agent = run_overview_agent
        slot_config = configs.get("overview.creator", {})
    elif doc_key == "requirements":
        run_agent = run_requirements_agent
        slot_config = configs.get("requirements.creator", {})
    elif doc_key == "design":
        run_agent = run_design_agent
        slot_config = configs.get("design.creator", {})
    elif doc_key == "tasks":
        run_agent = run_tasks_agent
        slot_config = configs.get("tasks.creator", {})
    else:
        run_agent = run_discovery_agent
        slot_config = configs.get("discovery.creator", {})

    # Override provider/model from request body if provided
    provider = (body.provider if body and body.provider else None) or slot_config.get(
        "provider", "openai"
    )
    model_name = (body.model if body and body.model else None) or (
        slot_config.get("model") or default_model_for(provider)
    )

    api_key = keys.get(provider)
    if not api_key:
        for p, k in keys.items():
            if k and p in LLM_PROVIDERS:
                provider = p
                api_key = k
                model_name = default_model_for(p)
                break

    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"No API key configured for {provider}. Add it in Settings → API Keys.",
        )

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        cancelled = threading.Event()

        def on_eval(evaluation: dict):
            """Called by RubricMiddleware in the worker thread. Thread-safe bridge to async."""
            if cancelled.is_set():
                return
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "rubric_evaluation", "data": evaluation},
            )

        def publish_status_message(status_message: str):
            """Called by agent to emit real-time status/thinking messages via SSE."""
            if cancelled.is_set():
                return
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "thinking", "data": {"message": status_message}},
            )

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

        stage_key = doc_key if doc_key != "brief" else "discovery"
        reviewer_slot_config = configs.get(f"{stage_key}.reviewer", {})
        configured_rev_provider = (reviewer_slot_config.get("provider") or "").strip()
        if configured_rev_provider and keys.get(configured_rev_provider):
            rev_provider = configured_rev_provider
            rev_model = reviewer_slot_config.get("model") or model_name
            rev_api_key = keys[configured_rev_provider]
        else:
            rev_provider = provider
            rev_model = model_name
            rev_api_key = api_key
        rev_rubric = DEFAULT_RUBRICS.get(stage_key)

        deadline = time.monotonic() + DESIGN_TIMEOUT_SECONDS
        execution_context = PhaseExecutionContext(
            project_id=project_id,
            user_id=str(current_user.id),
            access_token=current_user.access_token,
            api_key=api_key,
            provider=provider,
            model_name=model_name,
            custom_template=None,
            evaluation_listener=on_eval,
            status_listener=publish_status_message,
            spec_id=body.spec_id if body else None,
            cancelled=cancelled,
            deadline=deadline,
            reviewer_provider=rev_provider,
            reviewer_model=rev_model,
            reviewer_api_key=rev_api_key,
            reviewer_rubric=rev_rubric,
            max_iterations=3,
            content_language=_project.content_language if doc_key in DOCUMENT_PHASES else "es",
        )

        if doc_key == "design":
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                None,
                on_eval,
                publish_status_message,
                body.spec_id if body else None,
                cancelled,
            )
        else:
            future = loop.run_in_executor(
                executor,
                run_agent,
                execution_context,
            )

        try:
            yield ": connected\n\n"
            while not future.done():
                if await request.is_disconnected():
                    return
                if doc_key == "design" and time.monotonic() >= deadline:
                    cancelled.set()
                    raise TimeoutError("El proveedor tardó más de 3 minutos. Se conserva el diseño anterior; vuelve a intentar o cambia de modelo.")
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=1)
                    yield f"event: {data['event']}\ndata: {json.dumps(data['data'])}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
            result = future.result()
            evaluations = result.get("evaluations", []) if isinstance(result, dict) else []
            if doc_key == "specs":
                yield f"event: complete\ndata: {json.dumps({'specs': result.get('specs', []), 'evaluations': evaluations})}\n\n"
            elif doc_key == "design":
                yield f"event: complete\ndata: {json.dumps({'content': result.get('content', ''), 'evaluations': evaluations, 'design_files': result.get('design_files', '')})}\n\n"
            else:
                yield f"event: complete\ndata: {json.dumps({'content': result.get('content', ''), 'evaluations': evaluations})}\n\n"
        except LLMProviderError as exc:
            logger.warning("[generate_phase_stream] LLM Provider error: %s", exc.payload)
            yield f"event: error\ndata: {json.dumps({'error': exc.payload})}\n\n"
        except (ValueError, TimeoutError) as exc:
            logger.warning("[generate_phase_stream] Invalid or timed out generation: %s", exc)
            norm = normalize_llm_error(exc, provider=provider, model_name=model_name)
            if doc_key == "design":
                norm.update({
                    "code": "design_timeout" if isinstance(exc, TimeoutError) else "invalid_design",
                    "title_es": "El diseño tardó demasiado" if isinstance(exc, TimeoutError) else "Diseño incompleto",
                    "title_en": "Design generation timed out" if isinstance(exc, TimeoutError) else "Incomplete design",
                    "description_es": str(exc),
                    "description_en": "The model did not return a complete, valid design in time. Your previous design is preserved. Try again or select another model.",
                })
            yield f"event: error\ndata: {json.dumps({'error': norm})}\n\n"
        except Exception as exc:
            logger.error("[generate_phase_stream] Generator error: %s", exc, exc_info=True)
            norm = normalize_llm_error(exc, provider=provider, model_name=model_name)
            yield f"event: error\ndata: {json.dumps({'error': norm})}\n\n"
        finally:
            cancelled.set()
            # Consume exceptions from workers which finish after disconnection/timeout.
            future.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
            executor.shutdown(wait=False)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Agent Config CRUD ───────────────────────────────────────────


@router.get("/configs", response_model=AgentConfigsResponse)
@rate_limit("60/minute")
def get_configs(
    request: Request,
    project_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    if project_id:
        assert_project_owner(project_id, current_user.id)
    configs = AgentConfigService().get_or_default(
        current_user.access_token, current_user.id, project_id
    )
    rubrics = dict(DEFAULT_RUBRICS)
    return AgentConfigsResponse(configs={**configs, "_rubrics": rubrics})


@router.put("/configs/{slot_key}")
@rate_limit("30/minute")
def save_config(
    slot_key: str,
    request: Request,
    body: AgentConfigRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    if slot_key.startswith("project_"):
        project_id = slot_key[len("project_"):].split(".", 1)[0]
        assert_project_owner(project_id, current_user.id)
    return AgentConfigService().save(
        current_user.access_token,
        current_user.id,
        slot_key,
        body.provider,
        body.model,
        None,
    )


@router.get("/configs/defaults")
def get_defaults():
    from app.modules.agents.config_service import DEFAULT_CONFIGS

    rubrics = dict(DEFAULT_RUBRICS)
    return {"configs": DEFAULT_CONFIGS, "rubrics": rubrics}


@router.get("/projects/{project_id}/chat-history")
@router.get("/agents/projects/{project_id}/chat-history")
@rate_limit("60/minute")
async def get_project_chat_history(
    project_id: str,
    request: Request,
    doc_key: str = "brief",
    spec_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    """Get persisted chat history for a given project and document key / spec."""
    return get_chat_history_from_db(
        access_token=current_user.access_token,
        project_id=project_id,
        doc_key=doc_key,
        spec_id=spec_id,
    )


@router.post("/projects/{project_id}/chat")
@rate_limit("15/minute")
def project_phase_chat(
    project_id: str,
    request: Request,
    body: ChatRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    """Endpoint for in-context chat assistant per phase. Analyzes user request and returns proposal if applicable."""
    if body and body.spec_id:
        _assert_phase_writable(
            current_user.access_token,
            project_id,
            body.doc_key or "overview",
            body.spec_id,
        )
    keys = ApiKeysService().get_keys(current_user.access_token, current_user.id)
    configs = AgentConfigService().get_or_default(
        current_user.access_token,
        current_user.id,
        project_id,
    )

    dk = body.doc_key if body and body.doc_key else "discovery"
    raw_doc_key = dk
    if dk == "brief":
        dk = "discovery"
    slot_key = f"{dk}.creator"
    chat_slot = configs.get("chat", {})
    creator_slot = configs.get(slot_key, {})
    slot_config = (
        chat_slot
        if chat_slot.get("provider") and chat_slot.get("model")
        else creator_slot
    )

    provider = (body.provider if body and body.provider else None) or slot_config.get(
        "provider", "openai"
    )
    model_name = (body.model if body and body.model else None) or (
        slot_config.get("model") or default_model_for(provider)
    )

    api_key = keys.get(provider)
    if not api_key:
        for p, k in keys.items():
            if k and p in LLM_PROVIDERS:
                provider = p
                api_key = k
                model_name = default_model_for(p)
                break

    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"No API key configured for {provider}. Add it in Settings → API Keys.",
        )

    try:
        # 1. Save user message to DB
        save_chat_message_to_db(
            access_token=current_user.access_token,
            user_id=current_user.id,
            project_id=project_id,
            doc_key=raw_doc_key,
            spec_id=body.spec_id,
            role="user",
            agent_name=None,
            message_text=body.message,
        )

        if raw_doc_key == "specs":
            res = run_specs_chat_agent(
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
            )
        elif raw_doc_key == "overview":
            res = run_overview_chat_agent(
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
                spec_id=body.spec_id,
            )
        elif raw_doc_key == "requirements":
            res = run_requirements_chat_agent(
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
                spec_id=body.spec_id,
            )
        elif raw_doc_key == "roadmap":
            res = run_roadmap_chat_agent(
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
            )
        elif raw_doc_key == "design":
            res = run_design_chat_agent(
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
                spec_id=body.spec_id,
            )
        else:
            res = run_discovery_chat_agent(
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
            )

        # 2. Save agent response to DB
        raw_proposal = res.get("proposal")
        proposal_data = raw_proposal if res.get("has_proposal") and isinstance(raw_proposal, dict) else None
        if proposal_data is not None:
            proposal_data["status"] = "pending"
            if res.get("downstream_impacts"):
                proposal_data["downstream_impacts"] = res.get("downstream_impacts")
        elif res.get("has_proposal") and not isinstance(raw_proposal, dict):
            res["has_proposal"] = False
            res["proposal"] = None
        if not proposal_data and res.get("architecture_alert"):
            proposal_data = {"architecture_alert": res.get("architecture_alert")}

        saved_msg = save_chat_message_to_db(
            access_token=current_user.access_token,
            user_id=current_user.id,
            project_id=project_id,
            doc_key=raw_doc_key,
            spec_id=body.spec_id,
            role="agent",
            agent_name=f"Asistente de {raw_doc_key.capitalize()}",
            message_text=res.get("reply_text", ""),
            proposal_json=proposal_data,
        )

        if saved_msg and res.get("has_proposal") and isinstance(res.get("proposal"), dict):
            msg_id = str(saved_msg.get("id"))
            res["proposal"]["id"] = msg_id
            res["proposal"]["message_id"] = msg_id
            res["proposal"]["status"] = "pending"

        return res
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in project_phase_chat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Error procesando la solicitud del asistente") from e


@router.post("/projects/{project_id}/chat/stream")
@router.post("/agents/projects/{project_id}/chat/stream")
@rate_limit("15/minute")
async def project_phase_chat_stream(
    project_id: str,
    request: Request,
    body: ChatRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    """SSE streaming endpoint for in-context chat assistant per phase. Streams real-time chunks and completes with proposal."""
    if body and body.spec_id:
        await asyncio.to_thread(
            _assert_phase_writable,
            current_user.access_token,
            project_id,
            body.doc_key or "overview",
            body.spec_id,
        )
    keys = await asyncio.to_thread(
        ApiKeysService().get_keys, current_user.access_token, current_user.id
    )
    configs = await asyncio.to_thread(
        AgentConfigService().get_or_default,
        current_user.access_token,
        current_user.id,
        project_id,
    )

    dk = body.doc_key if body and body.doc_key else "discovery"
    raw_doc_key = dk
    if dk == "brief":
        dk = "discovery"
    slot_key = f"{dk}.creator"
    chat_slot = configs.get("chat", {})
    creator_slot = configs.get(slot_key, {})
    slot_config = (
        chat_slot
        if chat_slot.get("provider") and chat_slot.get("model")
        else creator_slot
    )

    provider = (body.provider if body and body.provider else None) or slot_config.get(
        "provider", "openai"
    )
    model_name = (body.model if body and body.model else None) or (
        slot_config.get("model") or default_model_for(provider)
    )

    api_key = keys.get(provider)
    if not api_key:
        for p, k in keys.items():
            if k and p in LLM_PROVIDERS:
                provider = p
                api_key = k
                model_name = default_model_for(p)
                break

    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"No API key configured for {provider}. Add it in Settings → API Keys.",
        )

    # 1. Save user message to DB without blocking the event loop
    await asyncio.to_thread(
        save_chat_message_to_db,
        access_token=current_user.access_token,
        user_id=current_user.id,
        project_id=project_id,
        doc_key=raw_doc_key,
        spec_id=body.spec_id,
        role="user",
        agent_name=None,
        message_text=body.message,
    )

    async def sse_generator():
        try:
            async for ev in stream_chat_agent(
                doc_key=raw_doc_key,
                project_id=project_id,
                user_id=current_user.id,
                access_token=current_user.access_token,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
                spec_id=body.spec_id,
            ):
                event_name = ev.get("event", "chunk")
                data_payload = ev.get("data", ev.get("chunk", ev.get("payload", {})))
                yield f"event: {event_name}\ndata: {json.dumps(data_payload)}\n\n"
        except LLMProviderError as exc:
            logger.warning("[stream_chat_agent] LLM Provider error: %s", exc.payload)
            yield f"event: error\ndata: {json.dumps({'error': exc.payload})}\n\n"
        except Exception as exc:
            logger.error(f"Error in stream_chat_agent: {exc}", exc_info=True)
            norm = normalize_llm_error(exc, provider=provider, model_name=model_name)
            yield f"event: error\ndata: {json.dumps({'error': norm})}\n\n"

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.patch("/chat-messages/{message_id}/status")
@router.patch("/projects/{project_id}/chat-messages/{message_id}/status")
@rate_limit("30/minute")
async def update_message_proposal_status_endpoint(
    message_id: str,
    request: Request,
    body: UpdateMessageStatusRequest,
    project_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Update status ('applied' | 'discarded') inside a chat message's proposal_json."""
    if body.status not in ("applied", "discarded", "pending"):
        raise HTTPException(status_code=400, detail="Invalid status value")

    if project_id:
        assert_project_owner(project_id, current_user.id)

    updated = update_chat_message_proposal_status(
        access_token=current_user.access_token,
        message_id=message_id,
        status=body.status,
        user_id=current_user.id,
        project_id=project_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Message not found or update failed")

    return {"status": "success", "message": updated}
