import asyncio
import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.external_services import SSE_STREAM_HEADERS
from app.core.limiter import rate_limit
from app.modules.agents.translation_diagnostics import (
    TranslationFailureError,
    translation_error_code,
)
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.guards import get_authorized_project
from app.modules.projects.translation_lock import reserve_translation
from app.modules.projects.translation_service import preview, translate_project, translator_config

router = APIRouter(prefix="/projects", tags=["translation"])
logger = logging.getLogger(__name__)


class TranslationRequest(BaseModel):
    target_language: Literal["es", "en"]
    version: str = Field(min_length=64, max_length=64)


@router.get("/{project_id}/translation/preview")
@rate_limit("60/minute")
def translation_preview(
    project_id: str,
    request: Request,
    target_language: Literal["es", "en"],
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    return preview(project_id, current_user, target_language)


@router.post("/{project_id}/translation/stream")
@rate_limit("5/minute")
async def translation_stream(
    project_id: str,
    request: Request,
    body: TranslationRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    # Configuration errors are regular HTTP responses, before starting an SSE stream.
    inventory = await asyncio.to_thread(preview, project_id, current_user, body.target_language)
    if inventory["version"] != body.version:
        raise HTTPException(409, detail="translation_source_changed")
    if inventory["items"]:
        await asyncio.to_thread(translator_config, current_user, project_id)

    async def events():
        queue = asyncio.Queue()
        task = None
        try:
            with reserve_translation(project_id):
                task = asyncio.create_task(
                    translate_project(
                        project_id,
                        current_user,
                        body.target_language,
                        body.version,
                        lambda kind, data: queue.put_nowait((kind, data)),
                    )
                )
                while True:
                    if await request.is_disconnected():
                        return
                    if task.done() and queue.empty():
                        await task
                        break
                    try:
                        kind, data = await asyncio.wait_for(queue.get(), timeout=1)
                        yield f"event: {kind}\ndata: {json.dumps(data)}\n\n"
                    except TimeoutError:
                        yield ": keepalive\n\n"
        except Exception as error:
            code = translation_error_code(error)
            context = error.context if isinstance(error, TranslationFailureError) else {}
            payload = {"code": code, **context}
            logger.warning("Translation stopped: %s", json.dumps(payload))
            yield f"event: error\ndata: {json.dumps(payload)}\n\n"
        finally:
            if task is not None:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers=SSE_STREAM_HEADERS,
    )
