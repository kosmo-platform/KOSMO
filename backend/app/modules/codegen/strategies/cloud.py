"""Estrategia de ejecución en Sandbox Cloud (firma futura)."""
from __future__ import annotations

from collections.abc import AsyncIterator

from app.modules.codegen.engine import CodegenEngine
from app.modules.codegen.events import CodegenEvent
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle
from app.modules.codegen.strategies.base import CodegenStrategy


class CloudSandboxStrategy(CodegenStrategy):
    """Firma futura: proveedor genérico de sandbox remoto (upload specs / download artifacts)."""

    def provision(self, task: CodegenTask) -> RuntimeHandle:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")

    async def execute(
        self,
        handle: RuntimeHandle,
        engine: CodegenEngine,
        task: CodegenTask,
        prompt_override: str | None = None,
        *,
        prepare_workspace: bool | None = None,
        status_message: str | None = None,
    ) -> AsyncIterator[CodegenEvent]:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")
