"""Router SSE del módulo codegen.

POST /codegen/projects/{project_id}/generate/stream — generación con feed en vivo
    (frame inicial `event: run {run_id}`; los eventos llevan `seq` monótono).
GET  /codegen/runs/{run_id}/stream?after=<seq>   — reconexión estándar: replay + vivo.
GET  /codegen/runs/{run_id}                      — estado/final del run (gracia 10 min).
GET  /codegen/runs?project_id=                   — runs del usuario (recuperación).
POST /codegen/projects/{project_id}/cancel       — cancelación por run_id.

El pipeline corre en background (`CodegenService.start_generation`): el POST solo emite el frame
`run` y luego streamea igual que una reconexión (`subscribe_generation_events` desde seq 0). La desconexión
del cliente nunca cancela la generación.
"""
import asyncio
import traceback

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.core.config import settings
from app.core.errors import http_error
from app.core.external_services import SSE_STREAM_HEADERS
from app.core.limiter import rate_limit
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.codegen.db_profiles import build_default_steering_markdown, get_db_target
from app.modules.codegen.events import CODEGEN_EXECUTION_PHASES, error_event, event, to_sse
from app.modules.codegen.lock import CodegenLock
from app.modules.codegen.schemas import (
    CodegenCancelRequest,
    CodegenExecutionPhaseDescriptor,
    CodegenRequest,
    CodegenSettingsResponse,
    ProjectCodegenEligibilityResponse,
    TechnologyStackDescriptor,
)
from app.modules.codegen.service import CodegenError, CodegenService
from app.modules.codegen.templates import stack_config
from app.modules.projects.guards import get_authorized_project

router = APIRouter(prefix="/codegen", tags=["codegen"])

SSE_HEADERS = SSE_STREAM_HEADERS


@router.get("/settings", response_model=CodegenSettingsResponse)
def codegen_settings() -> CodegenSettingsResponse:
    """Política de generación del sistema (público, sin secretos).

    El frontend la consume para decidir UX (banner de GitHub, stack objetivo, concurrencia y lock);
    la autoridad real es el preflight del backend. Fuente: settings/.env.
    """
    database_target = get_db_target()
    selected_stack = stack_config(settings.codegen_stack)
    return CodegenSettingsResponse(
        retention=settings.codegen_retention,  # type: ignore[arg-type]
        sync_github=settings.codegen_sync_github,
        level=settings.codegen_level,  # type: ignore[arg-type]
        stack=settings.codegen_stack,
        strict_spec_order=settings.codegen_strict_spec_order,
        lock_mode=settings.codegen_lock_mode,  # type: ignore[arg-type]
        database_engine=database_target.engine_id,
        technology_stack=TechnologyStackDescriptor(
            stack_id=settings.codegen_stack,
            display_name=(
                selected_stack.get("display_name")
                or selected_stack.get("label")
                or settings.codegen_stack
            ),
            frontend_runtime=selected_stack.get("frontend_runtime", ""),
            backend_runtime=selected_stack.get("backend_runtime", ""),
            database_engine=database_target.engine_id,
            database_runtime=database_target.runtime_display_name,
        ),
        max_concurrent_runs_per_user=settings.codegen_max_concurrent_per_user,
        execution_phases=[
            CodegenExecutionPhaseDescriptor(**phase) for phase in CODEGEN_EXECUTION_PHASES
        ],
        default_steering_markdown=build_default_steering_markdown(),
    )


@router.get("/projects/{project_id}/eligibility", response_model=ProjectCodegenEligibilityResponse)
def get_project_codegen_eligibility(
    project_id: str,
    _current_user: CurrentUser = Depends(get_current_user),
    project=Depends(get_authorized_project),
) -> ProjectCodegenEligibilityResponse:
    """SSOT de elegibilidad por spec (autoridad frontera, cambios pendientes y bloqueos)."""
    active_run = CodegenService.get_active_generation(str(project.id))
    return CodegenLock(str(project.id)).evaluate_eligibility(active_run=active_run)


@router.post("/projects/{project_id}/generate/stream")
@rate_limit("10/minute")
async def generate_code_stream(
    project_id: str,
    request: Request,
    payload: CodegenRequest = Body(default_factory=CodegenRequest),
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    service = CodegenService()
    try:
        task = await asyncio.to_thread(
            service.prepare_generation_task, current_user, project_id, payload, defer_planning=True
        )
        # Registrar ANTES de emitir el primer frame: la suscripción inmediata del cliente
        # (o una reconexión temprana) ya encuentra el run.
        service.start_generation(task)
    except CodegenError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.message,
            headers={"X-Kosmo-Error-Code": exc.code},
        ) from exc

    async def generator():
        # El cliente conoce el run_id desde el primer frame: clave para la reconexión.
        yield to_sse(event("run", run_id=task.run_id))
        try:
            async for codegen_event in service.subscribe_generation_events(current_user.id, task.run_id, after=0):
                yield to_sse(codegen_event)
        except CodegenError as exc:
            yield to_sse(error_event(exc.code, exc.message))
        except Exception:  # red de seguridad del stream
            traceback.print_exc()
            yield to_sse(error_event("internal", "Error interno durante el stream; consulta los logs con el run_id."))

    return StreamingResponse(generator(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/runs/{run_id}/stream")
async def attach_codegen_stream(
    run_id: str,
    after: int = Query(default=0, ge=0),
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    service = CodegenService()
    # 404 HTTP real (no frame SSE): el frontend así distingue "run expirado"
    # y cae al documento durable doc_key="code".
    if service.get_generation_status(current_user.id, run_id) is None:
        raise http_error("La generación no existe o ya expiró", status_code=404)

    async def generator():
        try:
            async for codegen_event in service.subscribe_generation_events(current_user.id, run_id, after=after):
                yield to_sse(codegen_event)
        except CodegenError as exc:
            yield to_sse(error_event(exc.code, exc.message))
        except Exception:  # red de seguridad del stream
            traceback.print_exc()
            yield to_sse(error_event("internal", "Error interno durante el stream; consulta los logs con el run_id."))

    return StreamingResponse(generator(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/runs/{run_id}")
def get_codegen_run(
    run_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    status = CodegenService().get_generation_status(current_user.id, run_id)
    if status is None:
        raise http_error("La generación no existe o ya expiró", status_code=404)
    return status


@router.get("/runs")
def list_codegen_runs(
    project_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
) -> list[dict]:
    return CodegenService().list_active_generations(current_user.id, project_id=project_id)


@router.post("/projects/{project_id}/cancel")
def cancel_codegen(
    project_id: str,
    payload: CodegenCancelRequest = Body(...),
    current_user: CurrentUser = Depends(get_current_user),
    project=Depends(get_authorized_project),
) -> dict:
    service = CodegenService()
    task = service.get_generation_task(payload.run_id)
    active = CodegenService.get_active_generation(project.id)
    if task is not None and task.user_id == current_user.id and task.project_id == str(project.id):
        service.cancel_generation(payload.run_id)
    elif active is not None:
        raise http_error(
            "Hay otra generación activa en este proyecto; no se purgó su workspace",
            status_code=409,
        )
    else:
        # Sin run activo: cancelar solo limpia la spec afectada (si está identificada);
        # nunca purgar el workspace ni todas las specs completadas del proyecto si el run_id expiró.
        target_spec_id = service.find_persisted_spec_id_for_generation(
            current_user.id, project.id, payload.run_id
        ) or payload.spec_id
        if target_spec_id:
            lock = CodegenLock(str(project.id))
            if target_spec_id not in lock.implemented():
                CodegenService().reset_project_code(
                    current_user.id, project.id, spec_id=target_spec_id
                )
    return {"status": "cancelled"}
