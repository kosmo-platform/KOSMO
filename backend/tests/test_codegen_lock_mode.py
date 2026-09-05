from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.modules.codegen.lock import CodegenLock, LockedError
from app.modules.projects.router import _assert_doc_writable, _assert_project_accessible


def test_codegen_lock_mode_blocking_blocks_access():
    lock = CodegenLock("token", "proj-123")
    active_task = MagicMock()
    active_task.project_id = "proj-123"

    with patch.object(settings, "codegen_lock_mode", "blocking"):
        # With active run: should raise LockedError("project_blocked_generating")
        with pytest.raises(LockedError) as exc_info:
            lock.assert_project_accessible(active_task)
        assert exc_info.value.code == "project_blocked_generating"

        # Without active run: should not raise
        lock.assert_project_accessible(None)


def test_codegen_lock_mode_read_only_allows_read_access():
    lock = CodegenLock("token", "proj-123")
    active_task = MagicMock()
    active_task.project_id = "proj-123"

    with patch.object(settings, "codegen_lock_mode", "read-only"):
        # Even with active run, reading the project is accessible
        lock.assert_project_accessible(active_task)


def test_codegen_lock_mode_free_allows_all():
    lock = CodegenLock("token", "proj-123")
    active_task = MagicMock()
    active_task.project_id = "proj-123"

    with patch.object(settings, "codegen_lock_mode", "free"):
        lock.assert_project_accessible(active_task)
        # Should also allow doc writable
        lock.assert_doc_writable("brief", None, active_task)


def test_router_assert_project_accessible_raises_http_423():
    active_task = MagicMock()
    active_task.project_id = "proj-123"

    with (
        patch.object(settings, "codegen_lock_mode", "blocking"),
        patch("app.modules.codegen.service.CodegenService.active_run", return_value=active_task),
    ):
        with pytest.raises(HTTPException) as exc_info:
            _assert_project_accessible("proj-123")
        assert exc_info.value.status_code == 423
        assert "bloqueado" in exc_info.value.detail.lower()

    with (
        patch.object(settings, "codegen_lock_mode", "read-only"),
        patch("app.modules.codegen.service.CodegenService.active_run", return_value=active_task),
    ):
        # In read-only mode, assert_project_accessible does not block
        _assert_project_accessible("proj-123")


def test_router_assert_doc_writable_raises_http_423_when_blocking():
    active_task = MagicMock()
    active_task.project_id = "proj-123"

    with (
        patch.object(settings, "codegen_lock_mode", "blocking"),
        patch("app.modules.codegen.service.CodegenService.active_run", return_value=active_task),
    ):
        with pytest.raises(HTTPException) as exc_info:
            _assert_doc_writable("token", "proj-123", "brief", None)
        assert exc_info.value.status_code == 423
