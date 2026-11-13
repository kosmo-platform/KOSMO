import asyncio
import json

from langchain_core.messages import AIMessageChunk

from app.modules.agents.chat import chat_runners as runners
from app.modules.agents.chat.progress import progress_message


def test_stream_exposes_localizable_statuses_without_translating_user_content(monkeypatch):
    response = {
        "reply_text": "Review the proposal.",
        "has_proposal": True,
        "proposal": {
            "summary": "Change",
            "proposed_content": "# Original project name\nNew text",
            "changes": [],
        },
    }

    class Model:
        async def astream(self, *_args, **_kwargs):
            yield AIMessageChunk(content=json.dumps(response))

    monkeypatch.setattr(runners, "_resolve_model", lambda *_: Model())
    monkeypatch.setattr(
        runners, "_read_project_info_from_db", lambda *_: {"content_language": "en"}
    )
    monkeypatch.setattr(runners, "_get_conversation_history_messages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(runners, "save_chat_message_to_db", lambda **_: None)
    from app.modules.agents import propagation

    async def cascade(**kwargs):
        kwargs["on_progress"](progress_message("downstream", phase="specs"))
        return []

    monkeypatch.setattr(propagation, "propagate_cascade", cascade)

    async def collect():
        return [
            event
            async for event in runners.stream_chat_agent(
                "brief",
                "project",
                "user",
                "test",
                "test",
                "deepseek",
                "test-model",
                "Refine",
                current_content="# Original project name\nOriginal text",
            )
        ]

    events = asyncio.run(collect())
    logs = [event["data"] for event in events if event["event"] == "log"]
    assert {log["message_key"] for log in logs} == {
        f"chat.progress.{key}"
        for key in ["analysis", "draft", "sections", "validate", "downstream", "save"]
    }
    assert logs[0]["params"] == {"phase": "brief", "model": "test-model"}
    assert next(log for log in logs if log["message_key"].endswith("downstream"))["params"] == {
        "phase": "specs"
    }
    assert events[-1]["event"] == "complete"
    assert "Original project name" in events[-1]["data"]["proposal"]["proposed_content"]
