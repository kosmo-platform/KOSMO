"""
Sandbox abstraction for local code execution.

Strategy pattern: AbstractSandbox defines the interface.
LocalSandbox is the concrete implementation using tempfile + subprocess.
Tools receive AbstractSandbox via Dependency Injection — no coupling to concrete class.
"""

import os
import shutil
import tempfile
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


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
    def read_file(self, path: str) -> Optional[str]:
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
        """Destroy sandbox: kill processes, remove temp files."""
        ...


class LocalSandbox(AbstractSandbox):
    """Sandbox using tempfile for isolation and subprocess for command execution."""

    def __init__(self):
        self._root = tempfile.mkdtemp(prefix="kosmo_")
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
        return os.path.normpath(os.path.join(self._root, path.lstrip("/")))

    def write_file(self, path: str, content: str) -> None:
        full = self._resolve(path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)

    def read_file(self, path: str) -> Optional[str]:
        full = self._resolve(path)
        try:
            with open(full, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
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
            return CommandResult(
                result.returncode, result.stdout or "", result.stderr or ""
            )
        except subprocess.TimeoutExpired as e:
            return CommandResult(-1, "", f"Timeout ({timeout}s): {e}")

    def list_files(self, path: str) -> list[str]:
        full = self._resolve(path)
        if not os.path.isdir(full):
            return []
        return sorted(os.listdir(full))

    def cleanup(self) -> None:
        for proc in self._processes:
            try:
                proc.terminate()
            except Exception:
                pass
        shutil.rmtree(self._root, ignore_errors=True)
