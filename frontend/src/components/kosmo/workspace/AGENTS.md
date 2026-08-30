# `kosmo/workspace` — flujo SDD por proyecto

## Responsabilidad

`Workspace.tsx` y sus colaboradores muestran specs y fases, edición de documentos, chat, propuestas, diseño y diálogos de trabajo de agentes. Esta es la pieza que conecta el usuario con endpoints de generación SSE y datos del proyecto.

## Reglas de flujo

- Conserva la navegación por `projectId`, `specId` y fase; no asumas que la primera spec o documento existe.
- `PhaseEditor`, `VibeChat`, `DesignPhaseView` y `CodeGenView` tienen contratos de datos distintos: actualiza su hook/API y tipos de forma coordinada.
- `CodeGenView` genera código real vía `useCodeGen` → `streamCodeGen` (SSE a `/codegen/...`):
  sin porcentaje de progreso (barra indeterminada), toggles `retention`/`sync_github`, errores de
  preflight visibles con acceso a Ajustes. No reintroduzcas URLs hardcodeadas de localhost.
- Conserva el feedback SSE, estados de espera y cancelación/reintento; no bloquees la interfaz durante generación.
- Una propuesta solo se marca aplicada cuando el backend/persistencia lo confirma.
- Para contenido Mermaid/Markdown, utiliza los parsers/renderers existentes y conserva estados de error.

## Validación manual útil

Verifica navegación entre specs, carga de documento, envío/recepción de chat, una generación autorizada y la reapertura del proyecto para confirmar persistencia.
