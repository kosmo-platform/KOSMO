"""Regression tests for critical/high bugs fixed in the KOSMO full-repo audit."""
from __future__ import annotations

import base64
import json
import pathlib
import uuid
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from langchain_core.messages import AIMessage
from sqlalchemy import JSON, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.modules.agents.common.document_language import localize_instruction
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.phase_graph import (
    _parse_reviewer_json,
    execute_phase_creator_reviewer_graph,
)
from app.modules.agents.config_service import AgentConfigService
from app.modules.agents.models import AgentConfig
from app.modules.agents.propagation.downstream_analyzer import analyze_downstream_impact
from app.modules.api_keys.models import ApiKey
from app.modules.api_keys.service import ApiKeysService
from app.modules.codegen.events import CodegenEvent
from app.modules.codegen.parsers import OpenCodeEventParser, _redact_args
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.templates import (
    AUTOMATIC_RENDER_BLUEPRINT,
    automatic_render_yaml,
    render_yaml_for,
)
from app.modules.deployments import render_automation
from app.modules.deployments.models import Deployment
from app.modules.deployments.render_client import RenderError
from app.modules.deployments.schemas import DeploymentUpdateRequest
from app.modules.deployments.service import DeploymentService
from app.modules.github.service import _sanitize_git_workspace
from app.modules.projects.models import Document, Project, Spec
from app.modules.quality_gates import analyze_service, checklist_service, clarify_service
from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession
from app.modules.quality_gates.utils import clean_integrated_document


@pytest.fixture()
def audit_db(monkeypatch):
    for model_cls in (Project, Spec, Document, Deployment, ClarifySession, AnalysisReport, Checklist):
        for col in model_cls.__table__.columns:
            if type(col.type).__name__ in ("ARRAY", "JSONB"):
                monkeypatch.setattr(col, "type", col.type.with_variant(JSON(), "sqlite"))
    engine = create_engine("sqlite:///:memory:", future=True)
    ApiKey.__table__.create(engine)
    AgentConfig.__table__.create(engine)
    Project.__table__.create(engine)
    Spec.__table__.create(engine)
    Document.__table__.create(engine)
    Deployment.__table__.create(engine)
    ClarifySession.__table__.create(engine)
    AnalysisReport.__table__.create(engine)
    Checklist.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    @contextmanager
    def fake_session():
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    for mod in (
        "app.modules.api_keys.service",
        "app.modules.agents.config_service",
        "app.modules.deployments.service",
        "app.modules.deployments.render_automation",
        "app.modules.quality_gates.clarify_service",
        "app.modules.quality_gates.analyze_service",
        "app.modules.quality_gates.checklist_service",
        "app.modules.quality_gates.context_builder",
    ):
        monkeypatch.setattr(f"{mod}.get_sync_session", fake_session, raising=False)
    monkeypatch.setattr("app.db.session.get_sync_session", fake_session)
    monkeypatch.setattr("app.core.crypto.settings.encryption_key", Fernet.generate_key().decode())
    return fake_session


def test_parse_reviewer_json_rejects_unsatisfied_and_parses_scores():
    unsat = _parse_reviewer_json('{"status": "unsatisfied", "score": "42/100", "feedback": "Falta X"}')
    assert unsat is not None
    assert unsat.status == "needs_revision"
    assert unsat.score == 42

    not_sat = _parse_reviewer_json('{"status": "not_satisfied", "score": null}')
    assert not_sat is not None
    assert not_sat.status == "needs_revision"
    assert not_sat.score == 60

    ok = _parse_reviewer_json('{"status": "satisfied", "score": "104.9"}')
    assert ok is not None
    assert ok.status == "satisfied"
    assert ok.score == 100


@patch("app.modules.agents.common.phase_graph.get_chat_model")
def test_phase_graph_never_auto_approves_when_reviewer_fails(mock_get_model):
    creator_mock = MagicMock()
    creator_mock.invoke.return_value = AIMessage(
        content="# Documento\n\nContenido válido con suficiente longitud para superar el mínimo estructural."
    )
    reviewer_mock = MagicMock()
    reviewer_mock.with_structured_output.side_effect = RuntimeError("structured unavailable")
    reviewer_mock.invoke.side_effect = RuntimeError("reviewer network error")
    mock_get_model.side_effect = [creator_mock, reviewer_mock]

    evaluations: list[dict] = []
    ctx = PhaseExecutionContext(
        project_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        access_token="t",
        api_key="k",
        provider="openai",
        model_name="gpt-4o",
        max_iterations=1,
        evaluation_listener=evaluations.append,
    )
    result = execute_phase_creator_reviewer_graph(
        context=ctx,
        stage="brief",
        base_messages=[],
        reviewer_rubric="Rubric",
    )
    assert evaluations
    assert evaluations[0]["result"] == "needs_revision"
    assert result["evaluations"][0]["result"] == "needs_revision"


def test_config_service_partial_snapshot_and_integrity_error_recovery(audit_db, monkeypatch):
    user_id = str(uuid.uuid4())
    user_uuid = uuid.UUID(user_id)
    proj_id = str(uuid.uuid4())
    proj_uuid = uuid.UUID(proj_id)

    monkeypatch.setattr("app.modules.api_keys.service._validate_provider_api_key", lambda *args: (True, None))
    keys_svc = ApiKeysService()
    agents_svc = AgentConfigService()
    keys_svc.save_key("", user_id, "deepseek", "sk-" + ("a" * 24))

    with audit_db() as db:
        db.add(Project(id=proj_uuid, owner_id=user_uuid, name="Demo", description="Desc"))
        db.add(
            AgentConfig(
                user_id=user_uuid,
                slot_key=f"project_{proj_id}.discovery.creator",
                provider="deepseek",
                model="deepseek-chat",
                system_prompt="",
            )
        )

    configs = agents_svc.get_or_default("", user_id, proj_id)
    assert configs["discovery.creator"]["provider"] == "deepseek"
    assert configs["roadmap.creator"]["provider"] == "deepseek"

    # Simulate concurrent IntegrityError during snapshot flush
    with audit_db() as db, patch.object(
        db, "flush", side_effect=IntegrityError("dup", {}, Exception("unique"))
    ):
        refreshed = AgentConfigService.snapshot_project_configs_in_session(
            db, user_uuid, str(uuid.uuid4())
        )
        assert isinstance(refreshed, list)


def test_deployments_partial_urls_and_none_repo_name(audit_db):
    user_uuid = uuid.uuid4()
    proj_uuid = uuid.uuid4()
    with audit_db() as db:
        db.add(
            Project(
                id=proj_uuid,
                owner_id=user_uuid,
                name="App sin Repo",
                description="Desc",
                github_repo_name=None,
            )
        )
        db.add(
            Deployment(
                project_id=proj_uuid,
                provider="render",
                status="live",
                web_url="https://web.onrender.com",
                api_url=None,
                slug="",
            )
        )

    svc = DeploymentService()
    state, _deploy_url, expected = svc.get_state(str(user_uuid), str(proj_uuid))
    assert state is not None
    assert state.urls == {"web": "https://web.onrender.com"}
    assert "api" not in state.urls
    assert "web" in expected

    updated, _url, _exp = svc.update_status(
        str(user_uuid),
        str(proj_uuid),
        DeploymentUpdateRequest(status="awaiting_blueprint"),
    )
    assert updated.status == "awaiting_blueprint"


@pytest.fixture()
def render_deployment(audit_db, monkeypatch):
    project_id, user_id = uuid.uuid4(), uuid.uuid4()
    repo, branch = "example/app", "feat/app"
    with audit_db() as db:
        db.add(Project(id=project_id, owner_id=user_id, name="App", github_repo_name=repo, github_branch=branch))
    automation = render_automation.RenderAutomation(str(user_id))
    monkeypatch.setattr(automation.keys, "get_key", lambda _user, _provider: "example-key")
    render = MagicMock()
    render.workspace.return_value = "tea-123"
    render.find_blueprint.return_value = None
    render.blueprint.return_value = {
        "id": "exs-123", "status": "created", "name": f"kosmo-{project_id.hex}",
        "ownerId": "tea-123", "repo": f"https://github.com/{repo}",
        "branch": branch, "path": AUTOMATIC_RENDER_BLUEPRINT,
    }
    render.create.return_value = {
        "blueprint": render.blueprint.return_value, "planningOutcome": "planned",
        "sync": {"state": "created", "commit": {"id": "a" * 40}},
    }
    render.plan.return_value = render.create.return_value
    monkeypatch.setattr(render_automation, "RenderClient", lambda _key: render)
    contents = MagicMock(side_effect=lambda _repo, _ref, _path, _token: automatic_render_yaml(
        f"app-{project_id.hex[:6]}", str(project_id), "sqlite",
    ).strip())
    monkeypatch.setattr(render_automation, "_github_contents", contents)
    return automation, project_id, render, contents


def test_render_retries_approval_without_creating_duplicate_blueprints(audit_db, render_deployment):
    automation, project_id, render, contents = render_deployment
    render.approve.side_effect = [RenderError("render_unavailable"), {}]
    with pytest.raises(RenderError, match="render_unavailable"):
        automation.start(str(project_id))
    with audit_db() as db:
        row = db.query(Deployment).filter_by(project_id=project_id).one()
        assert row.render_blueprint["id"] == "exs-123"

    assert automation.start(str(project_id)).status == "deploying"
    render.create.assert_called_once()
    render.plan.assert_called_once_with("exs-123")
    assert render.approve.call_count == 2
    assert contents.call_args.args[1] == "a" * 40


def test_render_never_approves_a_different_plan(render_deployment):
    automation, project_id, render, contents = render_deployment
    contents.side_effect = [contents("", "", "", ""), "services: []"]
    with pytest.raises(RenderError, match="render_blueprint_modified"):
        automation.start(str(project_id))
    render.approve.assert_not_called()


def test_render_reuses_legacy_generated_blueprint(render_deployment, monkeypatch):
    automation, project_id, render, contents = render_deployment
    slug = f"app-{project_id.hex[:6]}"
    contents.side_effect = [
        None, render_yaml_for("fastapi-react", slug, engine="sqlite", legacy=True).strip(),
        automatic_render_yaml(slug, str(project_id), "sqlite").strip(),
    ]
    put = MagicMock(return_value=MagicMock(status_code=201))
    monkeypatch.setattr(render_automation.httpx, "put", put)

    assert automation.start(str(project_id)).status == "deploying"
    payload = put.call_args.kwargs["json"]
    assert payload["branch"] == "feat/app"
    assert "sha" not in payload
    assert base64.b64decode(payload["content"]).decode() == automatic_render_yaml(slug, str(project_id), "sqlite")
    render.approve.assert_called_once_with("exs-123")


def test_render_requires_both_services_live_at_same_commit(audit_db, render_deployment):
    automation, project_id, render, _ = render_deployment
    automation.start(str(project_id))
    with audit_db() as db:
        binding = db.query(Deployment).filter_by(project_id=project_id).one().render_blueprint
    render.blueprint.return_value.update(status="in_sync", resources=[
        {"type": "static_site", "id": "srv-web"}, {"type": "web_service", "id": "srv-api"},
    ])
    render.service.side_effect = lambda service: {
        "id": service, "repo": binding["repo"], "branch": binding["branch"],
        "serviceDetails": {"url": f"https://{binding['slug']}-{service[4:]}.onrender.com"},
    }
    render.deployment.side_effect = lambda service: {
        "status": "live", "commit": {"id": ("a" if service == "srv-web" else "b") * 40},
    }
    assert automation.status("key", binding).status == "deploying"
    render.deployment.side_effect = None
    render.deployment.return_value = {"status": "live", "commit": {"id": "b" * 40}}
    state = automation.status("key", binding)
    assert state.status == "live"
    assert state.commit_sha == "b" * 40
    assert state.urls["web"] == f"https://{binding['slug']}-web.onrender.com"


def test_render_detects_existing_services_and_tracks_the_next_push(monkeypatch):
    render = MagicMock()
    monkeypatch.setattr(render_automation, "RenderClient", lambda _key: render)
    render.services_by_name.return_value = [
        {
            "id": f"srv-{suffix}", "name": f"app-{suffix}", "type": kind,
            "repo": "https://github.com/example/app.git", "branch": "feat/app", "autoDeployTrigger": "commit",
            "serviceDetails": {"url": f"https://app-{suffix}.onrender.com"},
        }
        for kind, suffix in (("static_site", "web"), ("web_service", "api"))
    ]
    tip = MagicMock(return_value="a" * 40)
    monkeypatch.setattr(render_automation, "_github_tip", tip)
    render.deployment.return_value = {"status": "live", "commit": {"id": "a" * 40}}
    track = render_automation.RenderAutomation.track_existing
    source = ("render-key", "example/app", "feat/app", "app", "github-key")

    first = track(*source)
    assert first.provider == "render_tracked"
    assert first.status == "live"
    assert first.urls["web"] == "https://app-web.onrender.com"

    tip.return_value = "b" * 40
    assert track(*source).status == "deploying"
    render.deployment.side_effect = lambda service: {
        "status": "live", "commit": {"id": ("b" if service == "srv-web" else "a") * 40},
    }
    assert track(*source).status == "deploying"
    render.deployment.side_effect = None
    render.deployment.return_value = {"status": "live", "commit": {"id": "b" * 40}}
    assert track(*source).commit_sha == "b" * 40
    assert track(*source).status == "live"

    render.services_by_name.return_value[0]["rootDir"] = "src/frontend"
    assert track(*source).warning == "render_autodeploy_filtered"
    render.services_by_name.return_value[1]["branch"] = "main"
    mismatch = track(*source)
    assert mismatch.error == "render_service_branch_mismatch"
    assert mismatch.urls == {}
    render.blueprint.assert_not_called()
    render.create.assert_not_called()


def test_render_recovers_missing_blueprint_and_preserves_live_on_transient_errors(
    audit_db, render_deployment, monkeypatch
):
    from fastapi import Request

    from app.modules.auth.dependencies import CurrentUser
    from app.modules.deployments import router as deployments_router

    automation, project_id, render, _ = render_deployment
    user_id = str(automation.user_id)

    # First run creates exs-123 and fails approval so id stays persisted.
    render.approve.side_effect = [RenderError("render_unavailable"), {}]
    with pytest.raises(RenderError, match="render_unavailable"):
        automation.start(str(project_id))

    # Simulate Blueprint deleted in Render (404 -> render_not_available), then re-created as exs-456.
    new_bp = {
        **render.blueprint.return_value,
        "id": "exs-456",
    }
    render.blueprint.side_effect = [RenderError("render_not_available", 404), new_bp]
    render.create.return_value = {
        "blueprint": new_bp,
        "planningOutcome": "planned",
        "sync": {"state": "created", "commit": {"id": "a" * 40}},
    }
    started = automation.start(str(project_id))
    assert started.status == "deploying"
    with audit_db() as db:
        row = db.query(Deployment).filter_by(project_id=project_id).one()
        assert row.render_blueprint["id"] == "exs-456"
        assert row.slug == row.render_blueprint["slug"]
        owner_id = str(row.project.owner_id) if row.project else user_id

    # Now router GET /deployment marks live AND syncs web_url/status into DB.
    binding_slug = row.render_blueprint["slug"]
    render.blueprint.side_effect = None
    render.blueprint.return_value = {
        **new_bp,
        "status": "in_sync",
        "resources": [
            {"type": "static_site", "id": "srv-web"},
            {"type": "web_service", "id": "srv-api"},
        ],
    }
    render.service.side_effect = lambda service: {
        "id": service,
        "repo": "https://github.com/example/app",
        "branch": "feat/app",
        "serviceDetails": {"url": f"https://{binding_slug}-{service[4:]}.onrender.com"},
    }
    render.deployment.return_value = {"status": "live", "commit": {"id": "a" * 40}}

    req = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    user = CurrentUser(id=owner_id, email="u@example.com", access_token="tok")
    with audit_db() as db:
        project_obj = db.query(Project).filter_by(id=project_id).one()

    monkeypatch.setattr(deployments_router, "RenderAutomation", lambda _uid: automation)
    res_live = deployments_router.get_project_deployment(str(project_id), req, user, project_obj)
    assert res_live.deployment.status == "live"
    assert res_live.expected_urls["web"] == f"https://{binding_slug}-web.onrender.com"
    with audit_db() as db:
        persisted = db.query(Deployment).filter_by(project_id=project_id).one()
        assert persisted.status == "live"
        assert persisted.web_url == f"https://{binding_slug}-web.onrender.com"

    # Transient rate limit keeps persisted live state with a warning instead of failing.
    render.blueprint.side_effect = RenderError("render_rate_limited", 429)
    res_warn = deployments_router.get_project_deployment(str(project_id), req, user, project_obj)
    assert res_warn.deployment.status == "live"
    assert res_warn.deployment.warning == "render_rate_limited"
    assert res_warn.deployment.urls["web"] == f"https://{binding_slug}-web.onrender.com"

    # During incremental spec rebuild (deploying), previous live URL stays available.
    render.blueprint.side_effect = None
    render.deployment.return_value = {"status": "build_in_progress", "commit": {"id": "b" * 40}}
    res_rebuilding = deployments_router.get_project_deployment(str(project_id), req, user, project_obj)
    assert res_rebuilding.deployment.status == "deploying"
    assert res_rebuilding.deployment.urls["web"] == f"https://{binding_slug}-web.onrender.com"


def test_render_client_handles_malformed_json_gracefully(monkeypatch):
    client = render_automation.RenderClient("render-key")
    monkeypatch.setattr(client, "_request", lambda *_a, **_kw: [{"unexpected": True}])
    with pytest.raises(RenderError, match="render_invalid_response"):
        client.find_blueprint("tea-123", "kosmo-1", "https://github.com/a/b", "main")
    with pytest.raises(RenderError, match="render_invalid_response"):
        client.deployment("srv-123")


def test_github_sanitize_removes_gitdir_file(tmp_path):
    ws = tmp_path / "repo"
    ws.mkdir()
    git_file = ws / ".git"
    git_file.write_text("gitdir: /etc/sensitive\n", encoding="utf-8")
    _sanitize_git_workspace(ws)
    assert not git_file.exists()


def test_codegen_redacts_tool_call_args_and_api_keys(tmp_path):
    secret = "custom-provider-token-987654"
    redacted = _redact_args({"cmd": f"curl -H 'X-Key: {secret}'", "nested": ["sk-" + ("b" * 24)]})
    assert "sk-" + ("b" * 24) not in str(redacted["nested"])

    parser = OpenCodeEventParser()
    ev_list = list(
        parser.parse_line(
            json.dumps(
                {
                    "type": "tool.execute",
                    "part": {},
                    "properties": {"tool": "bash", "args": {"command": f"echo sk-{'c' * 24}"}},
                }
            )
        )
    )
    assert ev_list and "sk-" + ("c" * 24) not in str(ev_list[0].payload["args"])

    service = CodegenService()
    task = CodegenTask(
        run_id="r1",
        user_id="u1",
        project_id=str(uuid.uuid4()),
        project_name="Demo",
        spec_id=None,
        spec_name="Demo",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi+react",
        prompt="build",
        provider="deepseek",
        model="deepseek-chat",
        workspace_dir=tmp_path,
        repo_name="org/demo",
        branch="main",
        access_token="t",
        api_keys={"custom": secret},
    )
    ev = CodegenEvent(
        kind="tool_call",
        payload={"tool": "bash", "args": {"env": secret}, "output": f"leaked {secret}"},
    )
    published = service._emit_and_record_event(task, ev)
    assert secret not in str(published.payload["args"])
    assert secret not in published.payload["output"]


def test_clean_integrated_document_keeps_non_period_final_lines():
    original = (
        "# Requisitos: Pedidos\n\n"
        "### Requisito 1: Crear pedido\n"
        "Como mesero, quiero registrar pedidos.\n\n"
        "#### Funcionalidades\n"
        "1. Validar mesa activa:"
    )
    cleaned = clean_integrated_document(original, "requirements", original)
    assert cleaned.endswith("1. Validar mesa activa:")


def test_quality_gates_fail_closed_and_guard_design(audit_db, monkeypatch):
    user_id = str(uuid.uuid4())
    user_uuid = uuid.UUID(user_id)
    proj_id = str(uuid.uuid4())
    proj_uuid = uuid.UUID(proj_id)
    spec_id = str(uuid.uuid4())
    spec_uuid = uuid.UUID(spec_id)
    report_id = str(uuid.uuid4())
    clarify_id = str(uuid.uuid4())
    chk_id = str(uuid.uuid4())

    content_md = "# Requisitos: Demo\n\n" + ("Texto válido de especificación. " * 4)
    with audit_db() as db:
        db.add(Project(id=proj_uuid, owner_id=user_uuid, name="Demo", description="Desc"))
        db.add(Document(project_id=proj_uuid, spec_id=spec_uuid, doc_key="requirements", content=content_md, generated=True))
        db.add(Document(project_id=proj_uuid, spec_id=spec_uuid, doc_key="design", content='{"classes": []}', generated=True))
        db.add(
            AnalysisReport(
                id=uuid.UUID(report_id),
                project_id=proj_uuid,
                spec_id=spec_uuid,
                doc_key="requirements",
                findings=[{"id": "F1", "category": "gap", "severity": "high", "summary": "S", "recommendation": "R", "status": "open"}],
                coverage_map=[],
                metrics={"requirements_count": 1, "tasks_count": 0, "coverage_percentage": 80.0},
            )
        )
        db.add(
            ClarifySession(
                id=uuid.UUID(clarify_id),
                project_id=proj_uuid,
                spec_id=spec_uuid,
                doc_key="requirements",
                status="active",
                history=[{"question_id": "Q1", "question_number": 1, "category": "General", "question": "¿Flujo?", "why_it_matters": "Impacta flujo", "question_type": "short_answer", "status": "pending", "options": []}],
            )
        )
        db.add(
            Checklist(
                id=uuid.UUID(chk_id),
                project_id=proj_uuid,
                spec_id=spec_uuid,
                doc_key="design",
                items=[{"id": "C1", "dimension": " completeness", "scenario_type": "nominal", "question": "ok?", "status": "failed"}],
            )
        )

    broken_model = MagicMock()
    broken_model.invoke.side_effect = RuntimeError("provider down")
    for mod in (analyze_service, clarify_service):
        monkeypatch.setattr(mod, "_resolve_model", lambda *args, **kwargs: broken_model)

    with pytest.raises(HTTPException) as exc1:
        analyze_service.apply_analyze_remediations(
            access_token="t",
            project_id=proj_id,
            report_id=report_id,
            doc_key="requirements",
            spec_id=spec_id,
            accepted_finding_ids=["F1"],
            remediations_map={"F1": "Resolver F1"},
            user_id=user_id,
        )
    assert exc1.value.status_code == 502

    noop_analyze = analyze_service.apply_analyze_remediations(
        access_token="t",
        project_id=proj_id,
        report_id=report_id,
        doc_key="requirements",
        spec_id=spec_id,
        accepted_finding_ids=[],
        remediations_map={},
        user_id=user_id,
    )
    assert noop_analyze.findings[0].status == "open"

    with pytest.raises(HTTPException) as exc2:
        clarify_service.apply_clarify_batch_proposals(
            access_token="t",
            project_id=proj_id,
            session_id=clarify_id,
            doc_key="requirements",
            spec_id=spec_id,
            question_ids=["Q1"],
            answers={"Q1": "Usar flujo síncrono"},
            user_id=user_id,
        )
    assert exc2.value.status_code == 502

    # Explicit empty question_ids=[] should NOT apply Q1
    noop = clarify_service.apply_clarify_batch_proposals(
        access_token="t",
        project_id=proj_id,
        session_id=clarify_id,
        doc_key="requirements",
        spec_id=spec_id,
        question_ids=[],
        answers={},
        user_id=user_id,
    )
    assert noop.history[0].status == "pending"

    with pytest.raises(HTTPException) as exc3:
        checklist_service.apply_checklist_remediations(
            access_token="t",
            project_id=proj_id,
            checklist_id=chk_id,
            doc_key="design",
            spec_id=spec_id,
            failed_item_ids=["C1"],
            user_id=user_id,
        )
    assert exc3.value.status_code == 400


def test_design_propagation_uses_json_and_prompt_schema():
    prompt_path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "framework-requirements-assistant-kit"
        / "prompts"
        / "requirements-propagation-system.md"
    )
    prompt_txt = prompt_path.read_text(encoding="utf-8")
    assert '"add" | "modify" | "delete"' in prompt_txt
    assert '"detail"' in prompt_txt

    mock_model = MagicMock()
    mock_model.invoke.return_value.content = json.dumps(
        {
            "impact_level": "cambio_menor",
            "reasoning": "Se agregó método de validación.",
            "proposed_summary": "Se actualizó AuthService.",
            "changes": [{"action": "modify", "section": "AuthService", "detail": "Método verify()"}],
            "proposed_content": {
                "classes": [{"name": "AuthService", "stereotype": "service", "attributes": [], "methods": ["verify() -> bool"]}],
                "relationships": [],
            },
        }
    )
    res = analyze_downstream_impact(
        model=mock_model,
        source_original_content="# Requisitos",
        source_proposed_content="# Requisitos actualizados",
        proposed_change_summary="Agregar verify",
        downstream_artifact={
            "doc_key": "design",
            "spec_id": "s1",
            "spec_name": "Auth",
            "name": "Diseño Técnico: Auth",
            "content": '{"classes": [{"name": "AuthService"}], "relationships": []}',
        },
        source_doc_key="requirements",
    )
    assert res.impact_level == "cambio_menor"
    parsed_design = json.loads(res.proposed_content)
    assert parsed_design["classes"][0]["methods"] == ["verify() -> bool"]

    # Non-JSON proposed_content falls back safely to sin_cambio
    mock_model.invoke.return_value.content = json.dumps(
        {
            "impact_level": "cambio_mayor",
            "reasoning": "x",
            "proposed_summary": "y",
            "changes": [{"action": "modify", "section": "S", "detail": "D"}],
            "proposed_content": "# Markdown invalido para design JSON",
        }
    )
    res_bad = analyze_downstream_impact(
        model=mock_model,
        source_original_content="A",
        source_proposed_content="B",
        proposed_change_summary="C",
        downstream_artifact={
            "doc_key": "design",
            "spec_id": "s1",
            "spec_name": "Auth",
            "name": "Diseño",
            "content": '{"classes": [{"name": "AuthService"}], "relationships": []}',
        },
        source_doc_key="requirements",
    )
    assert res_bad.impact_level == "sin_cambio"
    assert res_bad.proposed_content.startswith('{"classes"')


def test_localize_instruction_en_cleans_spanish_ears_prohibitions():
    es_instr = (
        "En español usa conectores naturales (\"Cuando...\", \"El sistema debe...\"); "
        "NUNCA dejes palabras clave en inglés como \"When\", \"If\"."
    )
    en_instr = localize_instruction(es_instr, "en")
    assert "NUNCA dejes palabras clave en inglés" not in en_instr
    assert "English" in en_instr
