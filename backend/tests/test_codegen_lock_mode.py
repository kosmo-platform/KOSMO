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
        patch("app.modules.codegen.service.CodegenService.get_active_generation", return_value=active_task),
    ):
        with pytest.raises(HTTPException) as exc_info:
            _assert_project_accessible("proj-123")
        assert exc_info.value.status_code == 423
        assert "bloqueado" in exc_info.value.detail.lower()

    with (
        patch.object(settings, "codegen_lock_mode", "read-only"),
        patch("app.modules.codegen.service.CodegenService.get_active_generation", return_value=active_task),
    ):
        # In read-only mode, assert_project_accessible does not block
        _assert_project_accessible("proj-123")


def test_router_assert_doc_writable_raises_http_423_when_blocking():
    active_task = MagicMock()
    active_task.project_id = "proj-123"

    with (
        patch.object(settings, "codegen_lock_mode", "blocking"),
        patch("app.modules.codegen.service.CodegenService.get_active_generation", return_value=active_task),
    ):
        with pytest.raises(HTTPException) as exc_info:
            _assert_doc_writable("token", "proj-123", "brief", None)
        assert exc_info.value.status_code == 423


def test_strict_spec_order_blocks_overview_and_chat_of_later_specs():
    from app.modules.agents.router import _assert_phase_writable
    from app.modules.quality_gates.router import _assert_apply_writable

    specs = [
        {"id": "spec-1", "name": "Spec 1", "position": 0, "dependencies": []},
        {"id": "spec-2", "name": "Spec 2", "position": 1, "dependencies": []},
        {"id": "spec-3", "name": "Spec 3", "position": 2, "dependencies": []},
    ]

    with (
        patch.object(settings, "codegen_strict_spec_order", True),
        patch("app.modules.codegen.service.CodegenService.get_active_generation", return_value=None),
        patch.object(CodegenLock, "specs", return_value=specs),
        patch.object(CodegenLock, "implemented", return_value={"spec-1"}),
    ):
        # Spec 2 is next in order: overview, documents, apply are allowed
        _assert_phase_writable("token", "proj-123", "overview", "spec-2")
        _assert_doc_writable("token", "proj-123", "overview", "spec-2")
        _assert_apply_writable("token", "proj-123", "overview", "spec-2")

        # Spec 3 is out of order because Spec 2 has no code yet: all writers must raise 409
        for fn in (_assert_phase_writable, _assert_doc_writable, _assert_apply_writable):
            with pytest.raises(HTTPException) as exc_info:
                fn("token", "proj-123", "overview", "spec-3")
            assert exc_info.value.status_code == 409
            assert "Spec 2" in exc_info.value.detail

        # Spec 1 (already implemented) remains editable when no codegen run is active
        _assert_phase_writable("token", "proj-123", "overview", "spec-1")
