"""Contrato abstracto para estrategias de ejecución de generación de código."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from app.modules.codegen.engine import CodegenEngine
from app.modules.codegen.events import CodegenEvent
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle


class CodegenStrategy(ABC):
    """Patrón Strategy sobre el ciclo de vida del entorno de generación:

    provision -> execute(engine) -> collect -> cleanup(handle, retain_files)
    """

    @abstractmethod
    def provision(self, task: CodegenTask) -> RuntimeHandle:
        """Prepara el entorno y devuelve su handle (workspace/proceso/VM/contenedor)."""

    @abstractmethod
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
        """Ejecuta la generación streameando eventos; único punto que toca al engine."""

    @abstractmethod
    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        """Extrae el resultado del entorno ANTES de destruirlo."""

    @abstractmethod
    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        """Desmonta el entorno (siempre en finally). retain_files=False borra el workspace."""
