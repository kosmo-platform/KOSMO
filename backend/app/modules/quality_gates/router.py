"""
FastAPI Router for Quality Gates (Clarify, Checklist, Analyze).
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.limiter import rate_limit
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for
from app.modules.agents.config_service import AgentConfigService
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.guards import get_authorized_project
from app.modules.quality_gates.analyze_service import (
    apply_analyze_remediations,
    get_latest_analysis_report,
    run_cross_artifact_analysis,
    update_finding_status,
)
from app.modules.quality_gates.checklist_service import (
    apply_checklist_remediations,
    generate_phase_checklist,
    get_latest_checklist,
    update_checklist_items,
)
from app.modules.quality_gates.clarify_service import (
    apply_clarify_batch_proposals,
    handle_clarify_turn,
    reset_clarify_session,
)
from app.modules.quality_gates.schemas import (
    AnalysisReportResponse,
    AnalyzeApplyRequest,
    AnalyzeRequest,
    ChecklistGenerateRequest,
    ChecklistRemediateRequest,
    ChecklistResponse,
    ChecklistUpdateRequest,
    ClarifyApplyRequest,
    ClarifyRequest,
    ClarifySessionResponse,
    UpdateFindingStatusRequest,
)

router = APIRouter(prefix="/quality-gates", tags=["quality-gates"])


def _assert_apply_writable(
    access_token: str, project_id: str, doc_key: str, spec_id: str | None
) -> None:
    """Guard de integridad codegen para los applies que reescriben documentos.

    Con un run de codegen activo en el proyecto: docs globales bloqueados; docs de
    spec bloqueados si la spec está implementada/en curso/es upstream.
    Además (CODEGEN_STRICT_SPEC_ORDER=true): orden spec-por-spec.
    """
    from app.modules.codegen.lock import CodegenLock, LockedError
    from app.modules.codegen.service import CodegenService

    try:
        lock = CodegenLock(access_token, project_id)
        lock.assert_doc_writable(doc_key, spec_id, CodegenService.active_run(project_id))
        if spec_id:
            lock.assert_phase_order(spec_id)
    except LockedError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc


def _resolve_llm_credentials(
    access_token: str,
    user_id: str,
    project_id: str,
    req_provider: str | None,
    req_model: str | None,
    doc_key: str,
) -> tuple[str, str, str]:
    """Resolves provider, model_name, and API key from user keys and agent configs."""
    keys = ApiKeysService().get_keys(access_token, user_id)
    configs = AgentConfigService().get_or_default(access_token, user_id, project_id)

    dk = "discovery" if doc_key == "brief" else doc_key
    # Prefer reviewer slot for quality gates validation/reasoning, fallback to creator slot
    reviewer_config = configs.get(f"{dk}.reviewer", {})
    creator_config = configs.get(f"{dk}.creator", {})
    slot_config = reviewer_config if reviewer_config.get("provider") else creator_config

    provider = req_provider or slot_config.get("provider", "openai")
    model_name = req_model or slot_config.get("model", "gpt-4o")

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

    return provider, model_name, api_key


# ── CHECKLIST ENDPOINTS ──────────────────────────────────────────────────────

@router.post("/projects/{project_id}/checklist/generate", response_model=ChecklistResponse)
@rate_limit("10/minute")
async def generate_checklist_endpoint(
    project_id: str,
    request: Request,
    body: ChecklistGenerateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    provider, model_name, api_key = _resolve_llm_credentials(
        current_user.access_token,
        current_user.id,
        project_id,
        body.provider,
        body.model,
        body.doc_key,
    )
    return generate_phase_checklist(
        access_token=current_user.access_token,
        user_id=current_user.id,
        project_id=project_id,
        doc_key=body.doc_key,
        spec_id=body.spec_id,
        focus=body.focus,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
    )


@router.get("/projects/{project_id}/checklist", response_model=ChecklistResponse | None)
@rate_limit("60/minute")
async def get_checklist_endpoint(
    project_id: str,
    request: Request,
    doc_key: str = Query(..., description="Target phase doc_key"),
    spec_id: str | None = Query(None, description="Optional spec_id"),
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    return get_latest_checklist(
        access_token=current_user.access_token,
        project_id=project_id,
        doc_key=doc_key,
        spec_id=spec_id,
    )


@router.patch("/checklist/{checklist_id}", response_model=ChecklistResponse)
@rate_limit("30/minute")
async def update_checklist_endpoint(
    checklist_id: str,
    request: Request,
    body: ChecklistUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    res = update_checklist_items(
        access_token=current_user.access_token,
        checklist_id=checklist_id,
        items=body.items,
        user_id=current_user.id,
    )
    if not res:
        raise HTTPException(status_code=404, detail="Checklist not found")
    return res


@router.post("/projects/{project_id}/checklist/remediate", response_model=ChecklistResponse)
@rate_limit("10/minute")
async def remediate_checklist_endpoint(
    project_id: str,
    request: Request,
    body: ChecklistRemediateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    _assert_apply_writable(current_user.access_token, project_id, body.doc_key, body.spec_id)
    provider, model_name, api_key = _resolve_llm_credentials(
        current_user.access_token,
        current_user.id,
        project_id,
        None,
        None,
        body.doc_key,
    )
    return apply_checklist_remediations(
        access_token=current_user.access_token,
        project_id=project_id,
        checklist_id=body.checklist_id,
        doc_key=body.doc_key,
        spec_id=body.spec_id,
        failed_item_ids=body.failed_item_ids,
        user_id=current_user.id,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
    )


# ── CLARIFY ENDPOINTS ────────────────────────────────────────────────────────

@router.post("/projects/{project_id}/clarify", response_model=ClarifySessionResponse)
@rate_limit("10/minute")
async def clarify_turn_endpoint(
    project_id: str,
    request: Request,
    body: ClarifyRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    provider, model_name, api_key = _resolve_llm_credentials(
        current_user.access_token,
        current_user.id,
        project_id,
        body.provider,
        body.model,
        body.doc_key,
    )
    return handle_clarify_turn(
        access_token=current_user.access_token,
        user_id=current_user.id,
        project_id=project_id,
        doc_key=body.doc_key,
        spec_id=body.spec_id,
        answer=body.answer,
        skip=body.skip,
        finish_early=body.finish_early,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
    )


@router.post("/projects/{project_id}/clarify/reset")
@rate_limit("30/minute")
async def reset_clarify_endpoint(
    project_id: str,
    request: Request,
    doc_key: str = Query(...),
    spec_id: str | None = Query(None),
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    reset_clarify_session(
        access_token=current_user.access_token,
        project_id=project_id,
        doc_key=doc_key,
        spec_id=spec_id,
    )
    return {"status": "ok", "message": "Clarification session reset successfully."}


@router.post("/projects/{project_id}/clarify/apply", response_model=ClarifySessionResponse)
@rate_limit("10/minute")
async def apply_clarify_batch_endpoint(
    project_id: str,
    request: Request,
    body: ClarifyApplyRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    _assert_apply_writable(current_user.access_token, project_id, body.doc_key, body.spec_id)
    provider, model_name, api_key = _resolve_llm_credentials(
        current_user.access_token,
        current_user.id,
        project_id,
        None,
        None,
        body.doc_key,
    )
    return apply_clarify_batch_proposals(
        access_token=current_user.access_token,
        user_id=current_user.id,
        project_id=project_id,
        session_id=body.session_id,
        doc_key=body.doc_key,
        spec_id=body.spec_id,
        question_ids=body.question_ids,
        answers=body.answers,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
    )


# ── ANALYZE ENDPOINTS ────────────────────────────────────────────────────────

@router.post("/projects/{project_id}/analyze", response_model=AnalysisReportResponse)
@rate_limit("10/minute")
async def analyze_endpoint(
    project_id: str,
    request: Request,
    body: AnalyzeRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    provider, model_name, api_key = _resolve_llm_credentials(
        current_user.access_token,
        current_user.id,
        project_id,
        body.provider,
        body.model,
        body.doc_key,
    )
    return run_cross_artifact_analysis(
        access_token=current_user.access_token,
        user_id=current_user.id,
        project_id=project_id,
        doc_key=body.doc_key,
        spec_id=body.spec_id,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
    )


@router.get("/projects/{project_id}/analyze", response_model=AnalysisReportResponse | None)
@rate_limit("60/minute")
async def get_analysis_endpoint(
    project_id: str,
    request: Request,
    doc_key: str = Query(...),
    spec_id: str | None = Query(None),
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    return get_latest_analysis_report(
        access_token=current_user.access_token,
        project_id=project_id,
        doc_key=doc_key,
        spec_id=spec_id,
    )


@router.patch("/analyze/findings/{finding_id}")
@rate_limit("30/minute")
async def update_finding_endpoint(
    finding_id: str,
    request: Request,
    body: UpdateFindingStatusRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    ok = update_finding_status(
        access_token=current_user.access_token,
        finding_id=finding_id,
        new_status=body.status,
        user_id=current_user.id,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Finding not found")
    return {"status": "ok", "finding_id": finding_id, "new_status": body.status}


@router.post("/projects/{project_id}/analyze/apply", response_model=AnalysisReportResponse)
@rate_limit("10/minute")
async def apply_analyze_remediations_endpoint(
    project_id: str,
    request: Request,
    body: AnalyzeApplyRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _project=Depends(get_authorized_project),
):
    _assert_apply_writable(current_user.access_token, project_id, body.doc_key, body.spec_id)
    provider, model_name, api_key = _resolve_llm_credentials(
        current_user.access_token,
        current_user.id,
        project_id,
        None,
        None,
        body.doc_key,
    )
    return apply_analyze_remediations(
        access_token=current_user.access_token,
        project_id=project_id,
        report_id=body.report_id,
        doc_key=body.doc_key,
        spec_id=body.spec_id,
        accepted_finding_ids=body.accepted_finding_ids,
        remediations_map=body.remediations,
        user_id=current_user.id,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
    )
