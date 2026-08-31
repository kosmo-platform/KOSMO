"""Router SSE del módulo codegen.

POST /codegen/projects/{project_id}/generate/stream — generación con feed en vivo.
POST /codegen/projects/{project_id}/cancel          — cancelación por run_id.

Patrón SSE replicado de agents/router.py: StreamingResponse + generador async
(el service es async puro, sin executor). El contrato de eventos es el de events.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.codegen.events import error_event, to_sse
from app.modules.codegen.schemas import CodegenCancelRequest, CodegenRequest
from app.modules.codegen.service import CodegenService

router = APIRouter(prefix="/codegen", tags=["codegen"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.post("/projects/{project_id}/generate/stream")
async def generate_code_stream(
    project_id: str,
    payload: CodegenRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    service = CodegenService()
    task = service.build_task(current_user, project_id, payload)

    async def generator():
        try:
            async for event in service.start_run(task):
                yield to_sse(event)
        except Exception as exc:  # red de seguridad del stream
            import traceback

            traceback.print_exc()
            yield to_sse(error_event("internal", f"{type(exc).__name__}: {exc}"[:400]))

    return StreamingResponse(generator(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/projects/{project_id}/cancel")
def cancel_codegen(
    project_id: str,
    payload: CodegenCancelRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    CodegenService().cancel(payload.run_id)
    return {"status": "cancelled"}
