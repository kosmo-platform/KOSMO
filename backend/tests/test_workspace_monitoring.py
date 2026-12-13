from datetime import UTC, datetime, timedelta

from app.modules.projects.monitoring_router import (
    build_project_monitoring_response,
    build_workspace_monitoring_response,
)


def test_workspace_monitoring_aggregates_only_the_last_thirty_days() -> None:
    now = datetime(2026, 9, 25, 15, 0, tzinfo=UTC)
    response = build_workspace_monitoring_response(
        [
            {
                "project_id": "project-a",
                "project_name": "Project A",
                "input_tokens": 120,
                "output_tokens": 30,
                "input_cost": 0.001,
                "output_cost": 0.002,
                "total_cost": 0.003,
                "stage": "overview",
                "agent_role": "creator",
                "provider": "openai",
                "model": "gpt-4.1-mini",
                "created_at": now - timedelta(days=1),
            },
            {
                "project_id": "project-b",
                "project_name": "Project B",
                "input_tokens": 80,
                "output_tokens": 20,
                "input_cost": 0.002,
                "output_cost": 0.004,
                "total_cost": 0.006,
                "stage": "Checklist:Remediate:design",
                "agent_role": "checklist",
                "provider": "google",
                "model": "gemini-2.5-flash",
                "created_at": now,
            },
            {
                "project_id": "project-old",
                "project_name": "Old Project",
                "input_tokens": 999,
                "output_tokens": 999,
                "input_cost": 9,
                "output_cost": 9,
                "total_cost": 18,
                "stage": "code",
                "agent_role": "creator",
                "provider": "openai",
                "model": "gpt-4.1",
                "created_at": now - timedelta(days=30),
            },
        ],
        now=now,
    )

    assert response.hasRealData is True
    assert response.totalInputTokens == 200
    assert response.totalOutputTokens == 50
    assert response.totalCost == 0.009
    assert response.projectsWithUsageCount == 2
    assert response.modelsInUseCount == 2
    assert len(response.trend30d) == 30
    assert {item.role for item in response.roleCosts} == {"creator", "checklist_remediation"}
    assert [item.projectName for item in response.projectCosts] == ["Project B", "Project A"]


def test_workspace_monitoring_returns_a_complete_empty_time_series() -> None:
    now = datetime(2026, 9, 25, 15, 0, tzinfo=UTC)
    response = build_workspace_monitoring_response([], now=now)

    assert response.hasRealData is False
    assert response.totalCost == 0
    assert len(response.trend30d) == 30
    assert all(day.cost == 0 and day.tokens == 0 for day in response.trend30d)


def test_project_monitoring_emits_canonical_stage_and_role_identifiers() -> None:
    now = datetime(2026, 9, 25, 15, 0, tzinfo=UTC)
    response = build_project_monitoring_response(
        [
            {
                "input_tokens": 100,
                "output_tokens": 50,
                "input_cost": 0.001,
                "output_cost": 0.002,
                "total_cost": 0.003,
                "stage": "Checklist:Remediate:overview",
                "agent_role": "checklist",
                "provider": "openai",
                "model": "gpt-4.1-mini",
                "created_at": now,
            },
            {
                "input_tokens": 200,
                "output_tokens": 80,
                "input_cost": 0.004,
                "output_cost": 0.006,
                "total_cost": 0.01,
                "stage": "brief",
                "agent_role": "Agente",
                "provider": "anthropic",
                "model": "claude-sonnet-4-5",
                "created_at": now - timedelta(days=1),
            },
        ],
        now=now,
    )

    assert response.hasRealData is True
    assert {(item.canonicalStageId, item.canonicalRoleId) for item in response.stageCosts} == {
        ("overview", "checklist_remediation"),
        ("discovery", "creator"),
    }
    assert {(item.canonicalStageId, item.canonicalRoleId) for item in response.agentUsage} == {
        ("overview", "checklist_remediation"),
        ("discovery", "creator"),
    }
