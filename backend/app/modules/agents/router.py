"""FastAPI router for agent endpoints.

POST /agents/projects/{id}/generate/stream  — SSE endpoint for discovery generation
GET  /agents/configs                         — Get agent configs (with defaults)
PUT  /agents/configs/{slot_key}              — Save agent config for a slot
"""

import asyncio
import concurrent.futures
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.modules.agents.config_service import DEFAULT_RUBRICS, AgentConfigService
from app.modules.agents.schemas import (
    AgentConfigRequest,
    AgentConfigsResponse,
    ChatRequest,
    GenerateRequest,
    PromptUpdateRequest,
)
from app.modules.agents.service import (
    run_design_agent,
    run_discovery_agent,
    run_discovery_chat_agent,
    run_overview_agent,
    run_requirements_agent,
    run_roadmap_agent,
    run_specs_agent,
    run_tasks_agent,
    get_chat_history_from_db,
    save_chat_message_to_db,
)
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser, get_current_user

router = APIRouter(prefix="/agents", tags=["agents"])


# ── SSE: Generate Discovery ─────────────────────────────────────


@router.post("/projects/{project_id}/generate/stream")
async def generate_discovery_stream(
    project_id: str,
    request: Request,
    body: GenerateRequest | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    """SSE endpoint that streams rubric evaluations in real time during
    generation. Routes to discovery or specs agent based on doc_key."""

    doc_key = body.doc_key if body else "brief"

    # Load user config
    keys = ApiKeysService().get_keys(current_user.access_token, current_user.id)
    configs = AgentConfigService().get_or_default(current_user.access_token, current_user.id)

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
    model_name = (body.model if body and body.model else None) or slot_config.get("model", "gpt-4o")

    api_key = keys.get(provider)
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"No API key configured for {provider}. Add it in Settings → API Keys.",
        )

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def on_eval(evaluation: dict):
            """Called by RubricMiddleware in the worker thread. Thread-safe bridge to async."""
            iter_num = evaluation.get("iteration", 0) + 1
            res_str = evaluation.get("result", "unknown")
            expl = evaluation.get("explanation", "")
            print(f"📊 [RUBRIC EVALUATION] Iteración {iter_num}: Resultado='{res_str}' | {expl}")
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "rubric_evaluation", "data": evaluation},
            )

        def on_status(msg: str):
            """Called by agent to emit real-time status/thinking messages via SSE."""
            print(f"🧠 [AGENT THINKING] {msg}")
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "thinking", "data": {"message": msg}},
            )

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

        if doc_key in ["overview", "requirements", "design", "tasks"]:
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                slot_config.get("system_prompt"),
                on_eval,
                body.spec_id if body else None,
            )
        elif doc_key in ["brief", "roadmap"]:
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                slot_config.get("system_prompt"),
                on_eval,
                on_status,
            )
        else:
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                slot_config.get("system_prompt"),
                on_eval,
            )

        # Stream events while agent works
        while not future.done():
            if await request.is_disconnected():
                future.cancel()
                break

            try:
                data = await asyncio.wait_for(queue.get(), timeout=0.2)
                event = data["event"]
                payload = data["data"]
                if event == "rubric_evaluation":
                    # Serialize evaluations for SSE
                    serialized = {
                        "iteration": payload.get("iteration", 0),
                        "result": payload.get("result", "unknown"),
                        "explanation": payload.get("explanation", ""),
                        "criteria": [
                            {
                                "name": c.get("name", ""),
                                "passed": c.get("passed", False),
                                "gap": c.get("gap"),
                            }
                            for c in payload.get("criteria", [])
                        ],
                    }
                    yield f"event: {event}\ndata: {json.dumps(serialized)}\n\n"
                else:
                    yield f"event: {event}\ndata: {json.dumps(payload)}\n\n"
            except TimeoutError:
                yield ": keepalive\n\n"

        # Agent finished
        try:
            result = future.result()
            if doc_key == "specs":
                yield f"event: complete\ndata: {json.dumps({'specs': result.get('specs', [])})}\n\n"
            elif doc_key == "design":
                yield f"event: complete\ndata: {json.dumps({'content': result.get('content', ''), 'design_routes': result.get('design_routes', ''), 'design_api': result.get('design_api', ''), 'design_files': result.get('design_files', '')})}\n\n"
            else:
                yield f"event: complete\ndata: {json.dumps({'content': result.get('content', '')})}\n\n"
        except Exception as exc:
            exc_str = str(exc).lower()
            err_dict = {"code": "unknown_error", "status": 500, "message": str(exc)}
            if (
                "402" in exc_str
                or "insufficient_quota" in exc_str
                or "insufficient balance" in exc_str
            ):
                err_dict = {
                    "code": "insufficient_balance",
                    "status": 402,
                    "message": "Insufficient Balance",
                }
            elif (
                "401" in exc_str
                or "unauthorized" in exc_str
                or "invalid_api_key" in exc_str
                or "invalid api key" in exc_str
            ):
                err_dict = {"code": "invalid_key", "status": 401, "message": "Invalid API Key"}
            elif "429" in exc_str or "rate limit" in exc_str or "rate_limit" in exc_str:
                err_dict = {"code": "rate_limit", "status": 429, "message": "Rate Limit Exceeded"}
            elif (
                "503" in exc_str
                or "502" in exc_str
                or "network" in exc_str
                or "connect" in exc_str
                or "timeout" in exc_str
            ):
                err_dict = {"code": "network_error", "status": 503, "message": "Network Error"}

            yield f"event: error\ndata: {json.dumps({'error': err_dict})}\n\n"
        finally:
            executor.shutdown(wait=False)

@router.post("/projects/{project_id}/generate/stream")
async def generate_discovery_stream(
    project_id: str,
    request: Request,
    body: GenerateRequest | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    """SSE endpoint that streams rubric evaluations in real time during
    generation. Routes to discovery or specs agent based on doc_key."""

    doc_key = body.doc_key if body else "brief"

    # Load user config
    keys = ApiKeysService().get_keys(current_user.access_token, current_user.id)
    configs = AgentConfigService().get_or_default(current_user.access_token, current_user.id)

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
    model_name = (body.model if body and body.model else None) or slot_config.get("model", "gpt-4o")

    api_key = keys.get(provider)
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"No API key configured for {provider}. Add it in Settings → API Keys.",
        )

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def on_eval(evaluation: dict):
            """Called by RubricMiddleware in the worker thread. Thread-safe bridge to async."""
            iter_num = evaluation.get("iteration", 0) + 1
            res_str = evaluation.get("result", "unknown")
            expl = evaluation.get("explanation", "")
            print(f"📊 [RUBRIC EVALUATION] Iteración {iter_num}: Resultado='{res_str}' | {expl}")
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "rubric_evaluation", "data": evaluation},
            )

        def on_status(msg: str):
            """Called by agent to emit real-time status/thinking messages via SSE."""
            print(f"🧠 [AGENT THINKING] {msg}")
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"event": "thinking", "data": {"message": msg}},
            )

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

        if doc_key in ["overview", "requirements", "design", "tasks"]:
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                slot_config.get("system_prompt"),
                on_eval,
                body.spec_id if body else None,
            )
        elif doc_key in ["brief", "roadmap"]:
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                slot_config.get("system_prompt"),
                on_eval,
                on_status,
            )
        else:
            future = loop.run_in_executor(
                executor,
                run_agent,
                project_id,
                current_user.id,
                current_user.access_token,
                api_key,
                provider,
                model_name,
                slot_config.get("system_prompt"),
                on_eval,
            )

        # Stream events while agent works
        while not future.done():
            if await request.is_disconnected():
                future.cancel()
                break

            try:
                data = await asyncio.wait_for(queue.get(), timeout=0.2)
                event = data["event"]
                payload = data["data"]
                if event == "rubric_evaluation":
                    # Serialize evaluations for SSE
                    serialized = {
                        "iteration": payload.get("iteration", 0),
                        "result": payload.get("result", "unknown"),
                        "explanation": payload.get("explanation", ""),
                        "criteria": [
                            {
                                "name": c.get("name", ""),
                                "passed": c.get("passed", False),
                                "gap": c.get("gap"),
                            }
                            for c in payload.get("criteria", [])
                        ],
                    }
                    yield f"event: {event}\ndata: {json.dumps(serialized)}\n\n"
                else:
                    yield f"event: {event}\ndata: {json.dumps(payload)}\n\n"
            except TimeoutError:
                yield ": keepalive\n\n"

        # Agent finished
        try:
            result = future.result()
            if doc_key == "specs":
                yield f"event: complete\ndata: {json.dumps({'specs': result.get('specs', [])})}\n\n"
            elif doc_key == "design":
                yield f"event: complete\ndata: {json.dumps({'content': result.get('content', ''), 'design_routes': result.get('design_routes', ''), 'design_api': result.get('design_api', ''), 'design_files': result.get('design_files', '')})}\n\n"
            else:
                yield f"event: complete\ndata: {json.dumps({'content': result.get('content', '')})}\n\n"
        except Exception as exc:
            exc_str = str(exc).lower()
            err_dict = {"code": "unknown_error", "status": 500, "message": str(exc)}
            if (
                "402" in exc_str
                or "insufficient_quota" in exc_str
                or "insufficient balance" in exc_str
            ):
                err_dict = {
                    "code": "insufficient_balance",
                    "status": 402,
                    "message": "Insufficient Balance",
                }
            elif (
                "401" in exc_str
                or "unauthorized" in exc_str
                or "invalid_api_key" in exc_str
                or "invalid api key" in exc_str
            ):
                err_dict = {"code": "invalid_key", "status": 401, "message": "Invalid API Key"}
            elif "429" in exc_str or "rate limit" in exc_str or "rate_limit" in exc_str:
                err_dict = {"code": "rate_limit", "status": 429, "message": "Rate Limit Exceeded"}
            elif (
                "503" in exc_str
                or "502" in exc_str
                or "network" in exc_str
                or "connect" in exc_str
                or "timeout" in exc_str
            ):
                err_dict = {"code": "network_error", "status": 503, "message": "Network Error"}

            yield f"event: error\ndata: {json.dumps({'error': err_dict})}\n\n"
        finally:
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
async def get_configs(
    project_id: str | None = None, current_user: CurrentUser = Depends(get_current_user)
):
    configs = AgentConfigService().get_or_default(
        current_user.access_token, current_user.id, project_id
    )
    rubrics = dict(DEFAULT_RUBRICS)
    return AgentConfigsResponse(configs={**configs, "_rubrics": rubrics})


@router.put("/configs/{slot_key}")
async def save_config(
    slot_key: str,
    body: AgentConfigRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    return AgentConfigService().save(
        current_user.access_token,
        current_user.id,
        slot_key,
        body.provider,
        body.model,
        body.system_prompt,
    )


@router.patch("/configs/{slot_key}")
async def update_prompt(
    slot_key: str,
    body: PromptUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    return AgentConfigService().update_prompt(
        current_user.access_token,
        current_user.id,
        slot_key,
        body.system_prompt,
    )


@router.get("/configs/defaults")
async def get_defaults():
    from app.modules.agents.config_service import DEFAULT_CONFIGS

    rubrics = dict(DEFAULT_RUBRICS)
    return {"configs": DEFAULT_CONFIGS, "rubrics": rubrics}


@router.get("/projects/{project_id}/chat-history")
@router.get("/agents/projects/{project_id}/chat-history")
async def get_project_chat_history(
    project_id: str,
    doc_key: str = "brief",
    spec_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get persisted chat history for a given project and document key / spec."""
    return get_chat_history_from_db(
        access_token=current_user.access_token,
        project_id=project_id,
        doc_key=doc_key,
        spec_id=spec_id,
    )


@router.post("/projects/{project_id}/chat")
async def project_phase_chat(
    project_id: str,
    body: ChatRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Endpoint for in-context chat assistant per phase. Analyzes user request and returns proposal if applicable."""
    keys = ApiKeysService().get_keys(current_user.access_token, current_user.id)
    configs = AgentConfigService().get_or_default(
        current_user.access_token, current_user.id, project_id
    )

    dk = body.doc_key if body and body.doc_key else "discovery"
    raw_doc_key = dk
    if dk == "brief":
        dk = "discovery"
    slot_key = f"{dk}.creator"
    slot_config = configs.get(slot_key, {})

    provider = (body.provider if body and body.provider else None) or slot_config.get(
        "provider", "openai"
    )
    model_name = (body.model if body and body.model else None) or slot_config.get("model", "gpt-4o")

    api_key = keys.get(provider)
    if not api_key:
        for p, k in keys.items():
            if k and not str(p).startswith("_"):
                provider = p
                api_key = k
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
        proposal_data = res.get("proposal") if res.get("has_proposal") else None
        save_chat_message_to_db(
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

        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
