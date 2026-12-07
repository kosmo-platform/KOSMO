import json
from pathlib import Path
from unittest.mock import patch

from app.modules.codegen import telemetry_and_persistence
from app.modules.codegen.parsers import OpenCodeEventParser
from app.modules.codegen.schemas import CodegenTask


def _parse(payload: dict):
    return list(OpenCodeEventParser().parse_line(json.dumps(payload)))


def test_step_finish_emits_usage_with_cache_tokens():
    events = _parse(
        {
            "type": "step_finish",
            "part": {
                "type": "step-finish",
                "tokens": {
                    "input": 120,
                    "output": 30,
                    "reasoning": 5,
                    "cache": {"read": 400, "write": 10},
                },
                "cost": 0.0012,
            },
        }
    )

    assert len(events) == 1
    assert events[0].kind == "usage"
    assert events[0].payload == {
        "input_tokens": 120,
        "output_tokens": 30,
        "reasoning_tokens": 5,
        "cached_input_tokens": 400,
        "cache_creation_tokens": 10,
        "cost": 0.0012,
    }


def test_step_finish_accepts_top_level_tokens_and_cost():
    events = _parse(
        {
            "type": "step_finish",
            "tokens": {"input": 10, "output": 2},
            "cost": 0.0001,
        }
    )

    assert len(events) == 1
    assert events[0].kind == "usage"
    assert events[0].payload["input_tokens"] == 10
    assert events[0].payload["output_tokens"] == 2
    assert events[0].payload["cost"] == 0.0001


def test_step_start_does_not_emit_usage():
    assert _parse({"type": "step_start", "part": {"type": "step-start"}}) == []


def test_message_part_updated_step_finish_emits_usage():
    events = _parse(
        {
            "type": "message.part.updated",
            "properties": {
                "part": {
                    "type": "step-finish",
                    "tokens": {"input": 7, "output": 3},
                }
            },
        }
    )

    assert len(events) == 1
    assert events[0].kind == "usage"
    assert events[0].payload["input_tokens"] == 7
    assert events[0].payload["output_tokens"] == 3


def test_codegen_usage_is_recorded_once_with_reasoning_as_output():
    task = CodegenTask(
        user_id="user-1",
        access_token="token",
        project_id="project-1",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Módulo",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="deepseek",
        model="deepseek-flash",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=Path("."),
    )
    telemetry_and_persistence.accumulate_usage(
        task,
        {
            "input_tokens": 100,
            "output_tokens": 20,
            "reasoning_tokens": 5,
            "cached_input_tokens": 50,
            "cache_creation_tokens": 10,
            "cost": 0.002,
        },
    )

    with patch("app.modules.agents.token_tracking_service.record_token_usage") as record_usage:
        telemetry_and_persistence.record_codegen_usage(task)
        telemetry_and_persistence.record_codegen_usage(task)

    record_usage.assert_called_once_with(
        project_id="project-1",
        user_id="user-1",
        feature="code_generation",
        stage="Código",
        agent_role="OpenCode",
        provider="deepseek",
        model="deepseek-flash",
        input_tokens=160,
        output_tokens=25,
        cached_input_tokens=50,
        cache_creation_tokens=10,
        precalculated_costs={
            "input_cost": round(task.accumulated_input_cost, 6),
            "output_cost": round(task.accumulated_output_cost, 6),
            "total_cost": round(task.accumulated_total_cost, 6),
        },
    )

def test_parser_captures_opencode_session_id_for_resume():
    events = _parse(
        {
            "type": "step_start",
            "sessionID": "ses_abc123",
            "part": {"type": "step-start"},
        }
    )
    assert events[0].kind == "session"
    assert events[0].payload["session_id"] == "ses_abc123"

def test_opencode_diagnostic_reads_workspace_session_for_provider_balance(tmp_path):
    import sqlite3

    from app.modules.codegen.engine import OpenCodeEngine

    workspace = tmp_path / "workspace"
    db_dir = workspace / ".kosmo" / "opencode-home" / ".local" / "share" / "opencode"
    db_dir.mkdir(parents=True)
    db = db_dir / "opencode.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, time_updated INTEGER)")
        conn.execute("CREATE TABLE message (session_id TEXT, time_created INTEGER, data TEXT)")
        conn.execute(
            "INSERT INTO session VALUES (?, ?, ?)",
            ("ses_test", "/workspace", 1),
        )
        conn.execute(
            "INSERT INTO message VALUES (?, ?, ?)",
            (
                "ses_test",
                1,
                json.dumps(
                    {
                        "error": {
                            "name": "APIError",
                            "data": {
                                "message": "Insufficient Balance",
                                "statusCode": 402,
                            },
                        }
                    }
                ),
            ),
        )
    code, message = OpenCodeEngine._inspect_opencode_diagnostic(workspace, 1, [])
    assert code == "insufficient_balance"
    assert "créditos" in message
