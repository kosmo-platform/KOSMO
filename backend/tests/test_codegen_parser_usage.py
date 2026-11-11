import json
from pathlib import Path
from unittest.mock import patch

from app.modules.codegen.parsers import OpenCodeEventParser
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService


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
    CodegenService._accumulate_usage(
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
        CodegenService._record_codegen_usage(task)
        CodegenService._record_codegen_usage(task)

    record_usage.assert_called_once_with(
        project_id="project-1",
        user_id="user-1",
        feature="code_generation",
        stage="Código",
        agent_role="OpenCode",
        provider="deepseek",
        model="deepseek-flash",
        input_tokens=100,
        output_tokens=25,
        cached_input_tokens=50,
        cache_creation_tokens=10,
    )
