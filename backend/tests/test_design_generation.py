"""Design failures must terminate visibly and preserve the previous artifacts."""
import asyncio
import json
import threading
import time
import unittest
import uuid
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessageChunk
from sqlalchemy import Column, MetaData, Table, Uuid, create_engine, event, select
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401 - register relationships for the isolated ORM test
from app.modules.agents import router
from app.modules.agents.common.content_sanitizers import _extract_design_artifacts
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.design_generation import (
    check_generation_active,
    save_design_artifacts,
    stream_design_output,
    validate_design_artifacts,
)
from app.modules.agents.runners import design_runner
from app.modules.agents.schemas import GenerateRequest
from app.modules.agents.service import AgentsService
from app.modules.auth.dependencies import CurrentUser
from app.modules.projects.models import Document

TREE = "src/\n├── backend/\n│   └── main.py [Nuevo]\n└── frontend/"
DIAGRAM = json.dumps({
    "classes": [{"name": "Workflow", "attributes": ["+ id: UUID"], "methods": []}],
    "relationships": [],
})
OUTPUT = f"## 1. Árbol de Directorios del Proyecto\n```text\n{TREE}\n```\n\n## 2. Diagrama de Clases (Apollon)\n```json\n{DIAGRAM}\n```"


class DesignGenerationTests(unittest.TestCase):
    def run_agent(self, chunks, cancelled=None):
        statuses = []
        with ExitStack() as stack:
            model = stack.enter_context(patch.object(design_runner, "_resolve_model")).return_value
            async def stream(*args, **kwargs):
                for chunk in chunks:
                    yield chunk
            model.astream.side_effect = stream
            stack.enter_context(patch.object(design_runner, "_read_document", return_value="requirements"))
            stack.enter_context(patch.object(design_runner, "_read_spec_info_from_db", return_value={"name": "Workflow"}))
            stack.enter_context(patch.object(design_runner, "fetch_accumulated_project_context", return_value=""))
            saved = stack.enter_context(patch.object(design_runner, "save_design_artifacts"))
            try:
                result = design_runner.run_design_agent(
                    PhaseExecutionContext(
                        project_id="project",
                        user_id="user",
                        access_token="token",
                        api_key="test-key",
                        provider="deepseek",
                        model_name="deepseek-flash",
                        status_listener=statuses.append,
                        spec_id="spec",
                        cancelled=cancelled,
                    )
                )
                return result, statuses, saved, model
            except Exception:
                saved.assert_not_called()
                raise

    def test_streams_progress_then_saves_both_valid_artifacts_before_success(self):
        chunks = [AIMessageChunk(content=OUTPUT[:120]), AIMessageChunk(content=OUTPUT[120:])]
        result, statuses, saved, model = self.run_agent(chunks)
        saved.assert_called_once_with("project", "spec", TREE, DIAGRAM)
        self.assertEqual(json.loads(result["content"])["classes"][0]["name"], "Workflow")
        self.assertTrue(any("Recibiendo diseño" in status for status in statuses))
        model.invoke.assert_not_called()
        system_prompt = model.astream.call_args.args[0][0].content
        self.assertNotIn("graph LR", system_prompt)

    def test_rejects_empty_invalid_and_truncated_output_without_saving(self):
        for chunk in (
            AIMessageChunk(content=""),
            AIMessageChunk(content="No pude generar el diseño"),
            AIMessageChunk(content=OUTPUT, response_metadata={"finish_reason": "length"}),
        ):
            with self.subTest(content=chunk.content[:20]), self.assertRaises((ValueError, RuntimeError)):
                self.run_agent([chunk])

    def test_cancelled_worker_cannot_save_late_response(self):
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(RuntimeError):
            self.run_agent([AIMessageChunk(content=OUTPUT)], cancelled)
        with self.assertRaises(TimeoutError):
            check_generation_active(threading.Event(), time.monotonic() - 1)

    def test_validation_rejects_unknown_relations_and_missing_tree(self):
        model = json.loads(DIAGRAM)
        model["relationships"] = [{"source": "Workflow", "target": "Missing", "type": "ClassDependency"}]
        for tree, content in (("", DIAGRAM), (TREE, json.dumps(model)), (TREE, '{"classes":[')):
            with self.subTest(content=content), self.assertRaises(ValueError):
                validate_design_artifacts(tree, content)
        files, _ = _extract_design_artifacts(DIAGRAM)
        self.assertEqual(files, "")

    def test_database_failure_rolls_back_both_artifacts(self):
        engine = create_engine("sqlite://")
        project_id = uuid.uuid4()
        projects = Table("projects", MetaData(), Column("id", Uuid, primary_key=True))
        projects.create(engine)
        Document.__table__.create(engine)
        with engine.begin() as conn:
            conn.execute(projects.insert().values(id=project_id))
            conn.execute(Document.__table__.insert(), [
                {"id": uuid.uuid4(), "project_id": project_id, "doc_key": key, "content": "previous", "generated": True}
                for key in ("design_files", "design")
            ])

        @contextmanager
        def session():
            with Session(engine) as db:
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

        def fail_second_update(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE documents") and DIAGRAM in str(parameters):
                raise RuntimeError("Simulated database failure")

        event.listen(engine, "before_cursor_execute", fail_second_update)
        with patch("app.modules.agents.design_generation.get_sync_session", session), self.assertRaises(RuntimeError):
            save_design_artifacts(str(project_id), None, TREE, DIAGRAM)
        event.remove(engine, "before_cursor_execute", fail_second_update)
        with engine.connect() as conn:
            self.assertEqual(conn.execute(select(Document.__table__.c.content)).scalars().all(), ["previous", "previous"])
        engine.dispose()


class DesignStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_tokens_still_times_out_and_closes_provider_stream(self):
        closed = asyncio.Event()

        async def stalled_stream(*args, **kwargs):
            try:
                await asyncio.sleep(3600)
                yield AIMessageChunk(content="never reached")
            finally:
                closed.set()

        model = SimpleNamespace(astream=stalled_stream)
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            await stream_design_output(model, [], [], threading.Event(), started + 0.05, None)
        self.assertTrue(closed.is_set())
        self.assertLess(time.monotonic() - started, 1)

    async def test_cancelling_while_waiting_for_first_token_closes_provider_stream(self):
        closed = asyncio.Event()
        cancelled = threading.Event()

        async def stalled_stream(*args, **kwargs):
            try:
                asyncio.get_running_loop().call_later(0.01, cancelled.set)
                await asyncio.sleep(3600)
                yield AIMessageChunk(content="never reached")
            finally:
                closed.set()

        with self.assertRaises(RuntimeError):
            await stream_design_output(SimpleNamespace(astream=stalled_stream), [], [], cancelled, time.monotonic() + 10, None)
        self.assertTrue(closed.is_set())

    async def response(self, worker):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(AgentsService, "assert_phase_writable"))
        stack.enter_context(patch("app.modules.agents.service.ApiKeysService.get_keys", return_value={"deepseek": "test-key"}))
        stack.enter_context(patch("app.modules.agents.service.AgentConfigService.get_or_default", return_value={}))
        stack.enter_context(patch.dict(AgentsService.PHASE_RUNNERS, {"design": (worker, "design.creator")}))
        request = SimpleNamespace(is_disconnected=unittest.mock.AsyncMock(return_value=False))
        return await router.generate_phase_stream.__wrapped__(
            "project", request, GenerateRequest(doc_key="design", spec_id="spec-1", provider="deepseek", model="deepseek-flash"),
            CurrentUser(id="user", email=None, access_token="token"), None,
        )

    async def test_deadline_emits_error_and_cancels_worker(self):
        stopped = threading.Event()

        def worker(context):
            context.cancelled.wait(2)
            stopped.set()
            return {"content": "late response"}

        with patch("app.modules.agents.service.DESIGN_TIMEOUT_SECONDS", 0):
            response = await self.response(worker)
            events = [part async for part in response.body_iterator]
        self.assertTrue(any("event: error" in part for part in events))
        self.assertFalse(any("event: complete" in part for part in events))
        await asyncio.to_thread(stopped.wait, 2)
        self.assertTrue(stopped.is_set())

    async def test_closing_stream_signals_cancellation(self):
        stopped = threading.Event()

        def worker(context):
            if context.cancelled.wait(2):
                stopped.set()
            return {"content": "late response"}

        response = await self.response(worker)
        await anext(response.body_iterator)
        await response.body_iterator.aclose()
        await asyncio.to_thread(stopped.wait, 2)
        self.assertTrue(stopped.is_set())


if __name__ == "__main__":
    unittest.main()
