"""FastAPI router for code generation endpoints."""

import json
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.modules.code_agents.schemas import CodeGenerationRequest, CodeAcceptRequest
from app.modules.code_agents.service import CodeAgentService
from app.modules.auth.dependencies import CurrentUser, get_current_user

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
        import traceback
        err = traceback.format_exc()
        async def error_gen():
            yield f"data: {json.dumps({'type': 'error', 'message': f'{str(e)[:500]}'})}\n\n"
        return StreamingResponse(
            error_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
