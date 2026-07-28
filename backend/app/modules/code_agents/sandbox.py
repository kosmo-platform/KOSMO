"""
Sandbox abstraction for local code execution.

Strategy pattern: AbstractSandbox defines the interface.
LocalSandbox is the concrete implementation using a user-specified directory + subprocess.
Tools receive AbstractSandbox via Dependency Injection — no coupling to concrete class.
Use create_sandbox() factory to instantiate the correct implementation.
"""

import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str


class AbstractSandbox(ABC):
    """Interface for sandbox implementations. Tools depend on this, not concrete classes."""

    @abstractmethod
    def write_file(self, path: str, content: str) -> None:
        """Write content to a file. Create parent directories if needed."""
        ...

    @abstractmethod
    def read_file(self, path: str) -> str | None:
        """Read file content. Returns None if file does not exist."""
        ...

    @abstractmethod
    def run_command(
        self,
        command: str,
        cwd: str = "/app",
        timeout: int = 120,
        background: bool = False,
    ) -> CommandResult:
        """Execute a shell command. background=True starts process without waiting."""
        ...

    @abstractmethod
    def list_files(self, path: str) -> list[str]:
        """List files and directories at a given path."""
        ...

    @abstractmethod
    def cleanup(self) -> None:
        """Release sandbox resources: kill spawned processes, close handles."""
        ...

    @abstractmethod
    def get_all_files(
        self,
        base_path: str = "/app",
        exclude_dirs: list[str] | None = None,
    ) -> list[dict[str, str]]:
        """Retrieve all text files under base_path."""
        ...

    @abstractmethod
    def read_runtime_log(self, stream: str, limit: int = 12000) -> str:
        """Read the trailing output of a managed background-process log."""
        ...


class LocalSandbox(AbstractSandbox):
    """Sandbox using a user-specified directory or local workspace persistent directory."""

    def __init__(self, target_dir: str | None = None, clean_app: bool = True):
        custom_dir = target_dir or os.getenv("KOSMO_OUTPUT_DIR") or os.getenv("KOSMO_CODE_DIR")
        if custom_dir and custom_dir.strip():
            self._root = os.path.abspath(custom_dir.strip())
            self._is_temp = False
        else:
            # Workspace root is the project directory (above backend/)
            backend_dir = os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            )
            # backend_dir = backend/app, we want the project root
            workspace_root = os.path.dirname(os.path.dirname(backend_dir))
            self._root = os.path.join(workspace_root, "generated_projects")
            self._is_temp = False

        os.makedirs(self._root, exist_ok=True)
        # Clean previous generation to prevent residual files from different specs
        if clean_app:
            prev_app = os.path.join(self._root, "app")
            if os.path.isdir(prev_app):
                shutil.rmtree(prev_app, ignore_errors=True)
        self._processes: list[subprocess.Popen] = []
        for d in [
            "/app/docs",
            "/app/backend",
            "/app/frontend",
            "/app/frontend/src/components",
            "/app/frontend/src/pages",
            "/app/frontend/src/services",
        ]:
            os.makedirs(os.path.join(self._root, d.lstrip("/")), exist_ok=True)

    def _resolve(self, path: str) -> str:
        """Map a virtual ``/app`` path to disk and reject every other root.

        Agent paths use POSIX syntax even on Windows.  Converting an arbitrary
        absolute path with ``lstrip`` made the boundary ambiguous and could
        reject otherwise-valid ``/app/frontend/...`` paths after resolution.
        Keep the virtual root explicit, then prove the resolved disk path is
        still under its corresponding physical directory.
        """
        raw_path = str(path)
        if len(raw_path) >= 3 and raw_path[0].isalpha() and raw_path[1:3] in {":/", ":\\"}:
            raise ValueError(f"Sandbox path escapes /app: {path}")
        virtual_path = raw_path.replace("\\", "/")
        if not virtual_path.startswith("/"):
            virtual_path = f"/app/{virtual_path.lstrip('/')}"

        virtual = PurePosixPath(virtual_path)
        if not virtual.is_absolute() or not virtual.parts or virtual.parts[1] != "app":
            raise ValueError(f"Sandbox path escapes /app: {path}")
        if any(part in {".", ".."} for part in virtual.parts):
            raise ValueError(f"Sandbox path escapes /app: {path}")

        # Do lexical containment here, before the target file exists.  Resolving
        # a not-yet-created nested path on Windows can traverse a transient
        # filesystem reparse point and falsely reject a normal agent write.
        # ``..`` and foreign roots were rejected above, and the agent has no
        # tool capable of creating links, so this keeps normal generated paths
        # within the virtual app tree without pre-resolving their targets.
        app_root = (Path(self._root).absolute() / "app").absolute()
        candidate = app_root.joinpath(*virtual.parts[2:]).absolute()
        try:
            candidate.relative_to(app_root)
        except ValueError as exc:
            raise ValueError(f"Sandbox path escapes /app: {path}") from exc
        return str(candidate)

    def write_file(self, path: str, content: str) -> None:
        full = self._resolve(path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)

    def read_file(self, path: str) -> str | None:
        full = self._resolve(path)
        try:
            with open(full, encoding="utf-8") as f:
                return f.read()
        # Agents occasionally probe a directory with read_file before using
        # list_files.  On Windows opening a directory raises PermissionError;
        # that must not abort the complete generation run.
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            return None

    def run_command(
        self,
        command: str,
        cwd: str = "/app",
        timeout: int = 120,
        background: bool = False,
    ) -> CommandResult:
        full_cwd = self._resolve(cwd)
        if background:
            bg_log = os.path.join(self._root, "bg_out.log")
            bg_err = os.path.join(self._root, "bg_err.log")
            with open(bg_log, "a") as out, open(bg_err, "a") as err:
                out.write(f"\n=== {command} ===\n")
                proc = subprocess.Popen(
                    command,
                    shell=True,
                    cwd=full_cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    start_new_session=os.name != "nt",
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
                )
            self._processes.append(proc)
            return CommandResult(0, "", "")
        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=full_cwd,
                input="y\n",
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return CommandResult(result.returncode, result.stdout or "", result.stderr or "")
        except subprocess.TimeoutExpired as e:
            return CommandResult(-1, "", f"Timeout ({timeout}s): {e}")

    def list_files(self, path: str) -> list[str]:
        full = self._resolve(path)
        if not os.path.isdir(full):
            return []
        return sorted(os.listdir(full))

    def cleanup(self) -> None:
        """Kill all spawned background processes."""
        for proc in self._processes:
            with suppress(Exception):
                if proc.poll() is None and os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        capture_output=True,
                        timeout=10,
                        check=False,
                    )
                elif proc.poll() is None:
                    os.killpg(os.getpgid(proc.pid), 15)
                proc.wait(timeout=5)
        self._processes.clear()

    def read_runtime_log(self, stream: str, limit: int = 12000) -> str:
        """Return a bounded tail of the stdout/stderr logs outside virtual /app."""
        if stream not in {"out", "err"}:
            raise ValueError("Unknown runtime log stream")
        path = os.path.join(self._root, "bg_out.log" if stream == "out" else "bg_err.log")
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - max(1, limit)))
                return handle.read()
        except FileNotFoundError:
            return ""

    def get_all_files(
        self,
        base_path: str = "/app",
        exclude_dirs: list[str] | None = None,
    ) -> list[dict[str, str]]:
        if exclude_dirs is None:
            exclude_dirs = [
                ".git",
                "node_modules",
                ".venv",
                "venv",
                "__pycache__",
                "dist",
                ".tanstack",
                ".vite",
                ".lovable",
            ]

        exclude_set = set(exclude_dirs)
        full_base = self._resolve(base_path)
        result = []

        if not os.path.exists(full_base):
            return result

        for root, dirs, files in os.walk(full_base):
            dirs[:] = [d for d in dirs if d not in exclude_set]

            for file in files:
                if file in exclude_set or file.endswith((".log", ".pyc", ".pyo")):
                    continue

                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, full_base).replace("\\", "/")

                try:
                    with open(full_path, encoding="utf-8") as f:
                        content = f.read()
                    result.append({"path": rel_path, "content": content})
                except Exception:
                    pass

        return result


def create_sandbox(target_dir: str | None = None, clean_app: bool = True) -> AbstractSandbox:
    """Factory for sandbox implementations.

    Returns LocalSandbox by default. Swap the concrete class here to switch
    to a different backend (e.g. DockerSandbox, MicroVMSandbox) without
    touching any client code — tools and agents depend only on AbstractSandbox.
    """
    return LocalSandbox(target_dir=target_dir, clean_app=clean_app)
