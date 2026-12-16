"""FastAPI router for agent endpoints.

POST /agents/projects/{id}/generate/stream  — SSE endpoint for SDD phase generation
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

from app.core.external_services import SSE_STREAM_HEADERS
from app.core.limiter import rate_limit
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.schemas import (
    AgentConfigRequest,
    AgentConfigsResponse,
    ChatRequest,
    GenerateRequest,
    SddWorkflowCatalogResponse,
)
from app.modules.agents.sdd_workflow_catalog import (
    get_sdd_workflow_catalog_payload,
    validate_phase_scope,
)
from app.modules.agents.service import AgentsService
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.guards import assert_project_owner, get_authorized_project

logger = logging.getLogger(__name__)


class UpdateMessageStatusRequest(BaseModel):
    status: str


router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("/projects/{project_id}/generate/stream")
@rate_limit("10/minute")
async def generate_phase_stream(
    project_id: str,
    request: Request,
    body: GenerateRequest | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    """SSE endpoint that streams rubric evaluations in real time during phase generation."""
    doc_key = body.doc_key if body else "brief"
    spec_id = body.spec_id if body else None

    if doc_key == "code":
        raise HTTPException(
            status_code=400,
            detail="La fase Code usa el endpoint de codegen: POST /codegen/projects/{project_id}/generate/stream",
        )
    validate_phase_scope(doc_key, spec_id)

    await asyncio.to_thread(AgentsService.assert_phase_writable, project_id, spec_id)

    prepared = await asyncio.to_thread(
        AgentsService.prepare_phase_generation,
        project_id=project_id,
        user_id=current_user.id,
        doc_key=doc_key,
        requested_provider=body.provider if body and body.provider else None,
        requested_model=body.model if body and body.model else None,
        project_language=getattr(_project, "content_language", "es") if _project else "es",
    )

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        cancelled = threading.Event()

        def on_eval(evaluation: dict):
            if cancelled.is_set():
                return
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "rubric_evaluation", "data": evaluation},
            )

        def publish_status_message(status_message: str):
            if cancelled.is_set():
                return
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "thinking", "data": {"message": status_message}},
            )

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        execution_context = AgentsService.build_execution_context(
            prepared=prepared,
            project_id=project_id,
            user_id=str(current_user.id),
            access_token=current_user.access_token,
            spec_id=spec_id,
            evaluation_listener=on_eval,
            status_listener=publish_status_message,
            cancelled=cancelled,
        )
        future = loop.run_in_executor(executor, prepared.run_agent, execution_context)

        try:
            yield ": connected\n\n"
            while not future.done():
                if await request.is_disconnected():
                    return
                if doc_key == "design" and execution_context.deadline and time.monotonic() >= execution_context.deadline:
                    cancelled.set()
                    raise TimeoutError(
                        "El proveedor tardó más de 3 minutos. Se conserva el diseño anterior; vuelve a intentar o cambia de modelo."
                    )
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
            norm = normalize_llm_error(exc, provider=prepared.provider, model_name=prepared.model_name)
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
            norm = normalize_llm_error(exc, provider=prepared.provider, model_name=prepared.model_name)
            yield f"event: error\ndata: {json.dumps({'error': norm})}\n\n"
        finally:
            cancelled.set()
            # Consume exceptions from workers which finish after disconnection/timeout.
            future.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
            executor.shutdown(wait=False)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers=SSE_STREAM_HEADERS,
    )


@router.get("/configs", response_model=AgentConfigsResponse)
@rate_limit("60/minute")
def get_configs(
    request: Request,
    project_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    if project_id:
        assert_project_owner(project_id, current_user.id)
    return AgentConfigsResponse(
        configs=AgentsService.get_configs_with_rubrics(current_user.id, project_id)
    )


@router.put("/configs/{slot_key}")
@rate_limit("30/minute")
def save_config(
    slot_key: str,
    request: Request,
    body: AgentConfigRequest,
    project_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    resolved_project_id = project_id
    if resolved_project_id:
        assert_project_owner(resolved_project_id, current_user.id)
    elif slot_key.startswith("project_"):
        if "." not in slot_key:
            assert_project_owner("", current_user.id)
        resolved_project_id = slot_key[len("project_"):].split(".", 1)[0]
        assert_project_owner(resolved_project_id, current_user.id)
    return AgentsService.save_config(
        user_id=current_user.id,
        slot_key=slot_key,
        provider=body.provider,
        model=body.model,
        project_id=resolved_project_id,
    )


@router.get("/sdd-workflow", response_model=SddWorkflowCatalogResponse)
def get_sdd_workflow_catalog() -> dict:
    """Devuelve el catálogo canónico del flujo SDD (fases, visibilidad, calidad y slots)."""
    return get_sdd_workflow_catalog_payload()


@router.get("/projects/{project_id}/chat-history")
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
    return AgentsService.get_chat_history(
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
    """Endpoint for in-context chat assistant per phase."""
    phase_or_document_key = body.doc_key if body and body.doc_key else "discovery"
    spec_id = body.spec_id if body else None
    validate_phase_scope(phase_or_document_key, spec_id)
    if spec_id:
        AgentsService.assert_phase_writable(project_id, spec_id)

    try:
        return AgentsService.execute_sync_chat(
            project_id=project_id,
            user_id=current_user.id,
            phase_or_document_key=phase_or_document_key,
            message=body.message,
            spec_id=spec_id,
            current_content=body.current_content,
            requested_provider=body.provider if body and body.provider else None,
            requested_model=body.model if body and body.model else None,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in project_phase_chat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Error procesando la solicitud del asistente") from e


@router.post("/projects/{project_id}/chat/stream")
@rate_limit("15/minute")
async def project_phase_chat_stream(
    project_id: str,
    request: Request,
    body: ChatRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    """SSE streaming endpoint for in-context chat assistant per phase."""
    phase_or_document_key = body.doc_key if body and body.doc_key else "discovery"
    spec_id = body.spec_id if body else None
    validate_phase_scope(phase_or_document_key, spec_id)
    if spec_id:
        await asyncio.to_thread(AgentsService.assert_phase_writable, project_id, spec_id)

    provider, model_name, api_key = await asyncio.to_thread(
        AgentsService.prepare_stream_chat,
        project_id=project_id,
        user_id=current_user.id,
        phase_or_document_key=phase_or_document_key,
        message=body.message,
        spec_id=spec_id,
        requested_provider=body.provider if body and body.provider else None,
        requested_model=body.model if body and body.model else None,
    )

    async def sse_generator():
        try:
            async for ev in AgentsService.stream_chat_events(
                doc_key=phase_or_document_key,
                project_id=project_id,
                user_id=current_user.id,
                api_key=api_key,
                provider=provider,
                model_name=model_name,
                message=body.message,
                current_content=body.current_content,
                spec_id=spec_id,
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
        headers=SSE_STREAM_HEADERS,
    )


@router.patch("/chat-messages/{message_id}/status")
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

    updated = AgentsService.update_proposal_status(
        message_id=message_id,
        status=body.status,
        user_id=current_user.id,
        project_id=project_id,
    )
    return {"status": "success", "message": updated}
