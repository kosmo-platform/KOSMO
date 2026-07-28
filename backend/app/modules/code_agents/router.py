"""FastAPI router for code generation endpoints."""

import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.code_agents.schemas import CodeGenerationRequest, CodeRepairRequest
from app.modules.code_agents.service import CodeAgentService

router = APIRouter(prefix="/code-agent", tags=["code-agent"])

code_agent_service = CodeAgentService()


@router.post("/{project_id}/generate")
async def generate_code(
    project_id: str,
    request: CodeGenerationRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Start code generation for a spec. Returns SSE stream with progress."""
    try:
        generator = await code_agent_service.generate_code(
            access_token=current_user.access_token,
            user_id=current_user.id,
            project_id=project_id,
            request=request,
        )
        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception as e:
        msg = str(e)[:500]

        async def error_gen():
            yield f"data: {json.dumps({'type': 'error', 'message': f'{msg}'})}\n\n"

        return StreamingResponse(
            error_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )


@router.get("/{project_id}/runs/{run_id}/diagnostics")
async def get_run_diagnostics(
    project_id: str,
    run_id: str,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Read bounded diagnostics for the caller's active local generation run."""
    try:
        return code_agent_service.get_run_diagnostics(current_user.id, project_id, run_id)
    except ValueError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/runs/{run_id}/repair")
async def repair_code(
    project_id: str,
    run_id: str,
    request: CodeRepairRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Apply a targeted AI repair to an active generated application via SSE."""
    generator = await code_agent_service.repair_code(
        access_token=current_user.access_token,
        user_id=current_user.id,
        project_id=project_id,
        run_id=run_id,
        request=request,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
