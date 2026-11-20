"""Pruebas unitarias para ContainerStrategy y utilidades de runtime de contenedor."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.strategies import ContainerStrategy, LocalStrategy, strategy_for
from app.modules.codegen.strategies._container_runtime import (
    RuntimeEnvironment,
    build_container_config,
    resolve_volume_binding,
)


class TestContainerRuntime(unittest.TestCase):
    def tearDown(self) -> None:
        import shutil
        tmp = Path(tempfile.gettempdir())
        shutil.rmtree(tmp / "test_ws_fail", ignore_errors=True)
        shutil.rmtree(tmp / "test_ws_ok", ignore_errors=True)
        shutil.rmtree(tmp / "test_ws_dummy", ignore_errors=True)
        shutil.rmtree(tmp / "test_ws_cancel_purge", ignore_errors=True)

    def test_runtime_environment_os(self) -> None:
        os_name = RuntimeEnvironment.get_os()
        self.assertIn(os_name, {"windows", "linux", "darwin"})

    def test_is_inside_docker_with_env(self) -> None:
        with patch.dict(os.environ, {"KOSMO_IN_CONTAINER": "true"}):
            self.assertTrue(RuntimeEnvironment.is_inside_docker())
        with patch.dict(os.environ, {"KOSMO_IN_CONTAINER": "0"}), patch("pathlib.Path.exists", return_value=False):
            self.assertFalse(RuntimeEnvironment.is_inside_docker())

    def test_detect_docker_url_with_custom_host(self) -> None:
        with patch.dict(os.environ, {"DOCKER_HOST": "tcp://192.168.1.100:2375"}):
            self.assertEqual(RuntimeEnvironment.detect_docker_url(), "tcp://192.168.1.100:2375")

    def test_resolve_volume_binding_host(self) -> None:
        p = Path("generated_projects/proj123/run_abc")
        binding = resolve_volume_binding(p, is_dood=False)
        self.assertIn(str(p.resolve()), binding)
        self.assertEqual(binding[str(p.resolve())], {"bind": "/workspace", "mode": "rw"})

    def test_resolve_volume_binding_dood(self) -> None:
        p = Path("generated_projects/proj123/run_abc")
        with patch.dict(os.environ, {"GENERATED_CODE_ROOT": ""}):
            binding = resolve_volume_binding(
                p,
                is_dood=True,
                host_workspace_root="/opt/kosmo/generated_projects",
            )
        expected_key = "/opt/kosmo/generated_projects/run_abc"
        self.assertIn(expected_key, binding)
        self.assertEqual(binding[expected_key], {"bind": "/workspace", "mode": "rw"})

    def test_dedicated_daemon_preserves_user_project_path(self) -> None:
        root = Path("/workspaces")
        workspace = root / "user123" / "project456"
        with patch.dict(os.environ, {"GENERATED_CODE_ROOT": str(root)}):
            binding = resolve_volume_binding(
                workspace, is_dood=True, host_workspace_root="/workspaces"
            )
        self.assertEqual(binding, {
            "/workspaces/user123/project456": {"bind": "/workspace", "mode": "rw"}
        })

    def test_dedicated_daemon_rejects_workspace_outside_root(self) -> None:
        with (
            patch.dict(os.environ, {"GENERATED_CODE_ROOT": "/workspaces"}),
            self.assertRaises(ValueError),
        ):
            resolve_volume_binding(
                Path("/outside/project456"), is_dood=True,
                host_workspace_root="/workspaces"
            )

    def test_resolve_volume_binding_dood_named_volume(self) -> None:
        p = Path("/app/generated_projects/usr123/proj456")
        with patch.dict(
            os.environ,
            {
                "KOSMO_IN_CONTAINER": "true",
                "GENERATED_CODE_ROOT": "/app/generated_projects",
                "CODEGEN_HOST_WORKSPACE_ROOT": "/host/workspaces",
            },
        ):
            binding = resolve_volume_binding(p, is_dood=True)
            self.assertIn("/host/workspaces/usr123/proj456", binding)
            self.assertEqual(
                binding["/host/workspaces/usr123/proj456"],
                {"bind": "/workspace", "mode": "rw"},
            )

        task = CodegenTask(
            user_id="usr_test",
            access_token="tok_test",
            project_id="prj_test",
            project_name="Proyecto Test",
            spec_id="spec_1",
            spec_name="Auth",
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="Genera autenticacion",
            provider="deepseek",
            model="deepseek-chat",
            api_keys={
                "DEEPSEEK_API_KEY": "sk-secret-ai",
                "DATABASE_URL": "postgresql://root:secret@db:5432/main",
                "POSTGRES_PASSWORD": "super_secret_postgres",
                "JWT_SECRET_KEY": "dont_leak_me",
            },
            repo_name=None,
            branch="main",
            workspace_dir=Path("generated_projects/test_ws"),
        )

        config = build_container_config(
            task=task,
            image="kosmo-codegen-runner:latest",
            cpus=2.5,
            memory="4g",
            workspace_dir=task.workspace_dir,
            is_dood=False,
        )

        env = config["environment"]
        self.assertEqual(env.get("DEEPSEEK_API_KEY"), "sk-secret-ai")
        self.assertNotIn("DATABASE_URL", env)
        self.assertNotIn("POSTGRES_PASSWORD", env)
        self.assertNotIn("JWT_SECRET_KEY", env)
        self.assertEqual(env.get("PLAYWRIGHT_BROWSERS_PATH"), "/opt/playwright")

        self.assertEqual(config["image"], "kosmo-codegen-runner:latest")
        self.assertEqual(config["nano_cpus"], 2_500_000_000)
        self.assertEqual(config["mem_limit"], "4g")
        self.assertEqual(config["working_dir"], "/workspace")
        self.assertIn("kosmo_managed", config["labels"])
        self.assertEqual(config["labels"]["project_id"], "prj_test")

    def test_strategy_factory(self) -> None:
        local_strat = strategy_for("local")
        self.assertIsInstance(local_strat, LocalStrategy)

        container_strat = strategy_for("container")
        self.assertIsInstance(container_strat, ContainerStrategy)

        docker_strat = strategy_for("docker")
        self.assertIsInstance(docker_strat, ContainerStrategy)

        with self.assertRaises(ValueError):
            strategy_for("unknown_strategy_xyz")

    def test_container_strategy_provision_failure_when_docker_down(self) -> None:
        strat = ContainerStrategy()
        task = CodegenTask(
            user_id="usr_test",
            access_token="tok_test",
            project_id="prj_test",
            project_name="Proyecto Test",
            spec_id="spec_1",
            spec_name="Auth",
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="Genera auth",
            provider="deepseek",
            model="deepseek-chat",
            api_keys={},
            repo_name=None,
            branch="main",
            workspace_dir=Path(tempfile.gettempdir()) / "test_ws_fail",
        )
        with patch("app.modules.codegen.strategies._container_runtime.RuntimeEnvironment.get_docker_client") as mock_client:
            mock_client.side_effect = RuntimeError("Docker daemon unreachable")
            with self.assertRaises(RuntimeError) as ctx:
                strat.provision(task)
            self.assertIn("Docker daemon unreachable", str(ctx.exception))

    def test_container_strategy_provision_success(self) -> None:
        strat = ContainerStrategy()
        task = CodegenTask(
            user_id="usr_test",
            access_token="tok_test",
            project_id="prj_test",
            project_name="Proyecto Test",
            spec_id="spec_1",
            spec_name="Auth",
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="Genera auth",
            provider="deepseek",
            model="deepseek-chat",
            api_keys={},
            repo_name=None,
            branch="main",
            workspace_dir=Path(tempfile.gettempdir()) / "test_ws_ok",
        )
        with patch("app.modules.codegen.strategies._container_runtime.RuntimeEnvironment.get_docker_client") as mock_client:
            mock_client.return_value = MagicMock()
            handle = strat.provision(task)
            self.assertEqual(handle.workspace_dir, task.workspace_dir)

    def test_container_strategy_cleanup_with_container(self) -> None:
        from app.modules.codegen.schemas import RuntimeHandle
        strat = ContainerStrategy()
        mock_container = MagicMock()
        mock_client = MagicMock()
        mock_client.containers.get.return_value = mock_container

        with patch("app.modules.codegen.strategies._container_runtime.RuntimeEnvironment.get_docker_client", return_value=mock_client):
            handle = RuntimeHandle(workspace_dir=Path(tempfile.gettempdir()) / "test_ws_dummy", container_id="cid_12345")
            strat.cleanup(handle, retain_files=True)
            mock_client.containers.get.assert_called_with("cid_12345")
            mock_container.stop.assert_called_with(timeout=2)
            mock_container.remove.assert_called_with(force=True)

    def test_kill_process_tree_calls_kill_on_adapter(self) -> None:
        from app.modules.codegen.engine import kill_process_tree
        mock_adapter = MagicMock()
        kill_process_tree(mock_adapter)
        mock_adapter.kill.assert_called_once()

    def test_container_strategy_cleanup_purges_files_when_retain_false(self) -> None:
        from app.modules.codegen.schemas import RuntimeHandle
        strat = ContainerStrategy()
        test_dir = Path(tempfile.gettempdir()) / "test_ws_cancel_purge"
        test_dir.mkdir(parents=True, exist_ok=True)
        (test_dir / "sample.txt").write_text("should be purged", encoding="utf-8")
        self.assertTrue(test_dir.exists())

        handle = RuntimeHandle(workspace_dir=test_dir)
        strat.cleanup(handle, retain_files=False)
        self.assertFalse(test_dir.exists())

    def test_default_codegen_strategy_is_docker_or_container(self) -> None:
        from app.core.config import Settings
        with patch.dict(os.environ, {}, clear=True):
            self.assertIn(Settings(_env_file=None).codegen_strategy, {"docker", "container"})

    def test_dood_requires_host_workspace_root_with_actionable_message(self) -> None:
        with (
            patch.dict(os.environ, {"GENERATED_CODE_ROOT": "/workspaces"}),
            self.assertRaisesRegex(ValueError, "CODEGEN_HOST_WORKSPACE_ROOT"),
        ):
            resolve_volume_binding(
                Path("/workspaces/user/project"), is_dood=True
            )

    def test_dood_windows_host_root_uses_windows_separators(self) -> None:
        with patch.dict(os.environ, {"GENERATED_CODE_ROOT": "/workspaces"}):
            binding = resolve_volume_binding(
                Path("/workspaces/user/project"),
                is_dood=True,
                host_workspace_root="C:/Kosmo/generated_projects",
            )
        self.assertIn("C:\\Kosmo\\generated_projects\\user\\project", binding)

    def test_agent_container_has_writable_temp_and_package_caches(self) -> None:
        task = CodegenTask(
            user_id="user",
            access_token="",
            project_id="project",
            project_name="Demo",
            spec_id=None,
            spec_name=None,
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="",
            provider="",
            model="",
            api_keys={},
            repo_name=None,
            branch="main",
            workspace_dir=Path("/tmp/kosmo-test-ws"),
        )
        config = build_container_config(
            task=task,
            image="image",
            cpus=1,
            memory="1g",
            workspace_dir=Path("/tmp/kosmo-test-ws"),
            is_dood=False,
        )
        env = config["environment"]
        self.assertEqual(env["TMPDIR"], "/tmp")
        self.assertEqual(env["BUN_INSTALL"], "/tmp/.bun")
        self.assertEqual(env["UV_CACHE_DIR"], "/tmp/uv-cache")

    def test_agent_config_persists_opencode_home_for_session_resume(self) -> None:
        task = CodegenTask(
            user_id="user",
            access_token="",
            project_id="project",
            project_name="Demo",
            spec_id=None,
            spec_name=None,
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="",
            provider="",
            model="",
            api_keys={},
            repo_name=None,
            branch="main",
            workspace_dir=Path("/tmp/kosmo-session-test"),
            session_id="ses_abc123",
        )
        config = build_container_config(
            task=task,
            image="image",
            cpus=1,
            memory="1g",
            workspace_dir=Path("/tmp/kosmo-session-test"),
            is_dood=False,
            prompt_override="corrige esto",
        )
        self.assertIn("--session", config["command"])
        self.assertIn("ses_abc123", config["command"])
        self.assertEqual(
            config["environment"]["HOME"],
            "/workspace/.kosmo/opencode-home",
        )


if __name__ == "__main__":
    unittest.main()
