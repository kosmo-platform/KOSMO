# `kosmo/workspace` — flujo SDD por proyecto

## Responsabilidad

`Workspace.tsx` y sus colaboradores muestran specs y fases, edición de documentos, chat, propuestas, diseño y diálogos de trabajo de agentes. Esta es la pieza que conecta el usuario con endpoints de generación SSE y datos del proyecto.

## Reglas de flujo

- **Cero mocks**: nunca mostrar contenido simulado. Si falta configuración (agente/API key) o el
  backend falla, se muestra una advertencia con CTAs ("Configurar agente" → Ajustes del proyecto →
  Coding Agents; "Ir a API Keys" → Ajustes globales). No reintroducir `SCRIPTS`/`MOCK_VARIANTS` en
  flujos de generación.
- `AgentWorkingModal` es SOLO para fases 1-7 (SSE real vía `streamDiscovery`). La fase `code` se
  enruta en `Workspace.startGenerate` al singleton `useCodeGen` (SSE `/codegen/...`); el backend
  rechaza `doc_key="code"` en el endpoint de fases (400).
- Conserva la navegación por `projectId`, `specId` y fase; no asumas que la primera spec o documento existe.
- `PhaseEditor`, `VibeChat`, `DesignPhaseView` y `CodeGenView` tienen contratos de datos distintos: actualiza su hook/API y tipos de forma coordinada.
- `CodeGenView` genera código real vía `useCodeGen` → `streamCodegenEvents`/`attachCodegenStream`
  (SSE a `/codegen/...`): sin porcentaje de progreso (barra indeterminada). La política
  (retention/sync_github/level) la define el sistema (`useCodegenSettings`) — NO hay toggles de
  retención/GitHub en la UI. Si `sync_github=true` y falta PAT o repo → banner ámbar de advertencia
  con CTAs (Conectar PAT / Vincular repositorio); el bloqueo real lo impone el preflight del
  backend. Errores con CTAs específicos (`llm_key_missing`→API Keys,
  `agent_code_not_configured`→Coding Agents, `github_repo_missing`→Repository,
  `github_not_linked`→API Keys, `github_push_failed`→Repository/PAT). No reintroduzcas URLs
  hardcodeadas de localhost ni bloques con rutas del servidor.
- `CodeGenerationWidget`/`CodeGenDetailModal` se montan GLOBALES en `src/routes/__root.tsx`
  (visibles en cualquier vista; NO montarlos de nuevo en Workspace u otras páginas). Muestran
  SOLO datos reales del run (fases, logs del terminal, tools, `files_count`/commit/duración,
  estado de despliegue, errores). Prohibido reintroducir porcentajes, árboles de salida falsos,
  rutas del workspace o tarjetas de stack hardcodeadas.
- **Despliegue (Render)**: la card de completado de `CodeGenView` muestra el estado del
  despliegue vía `useDeployment` (chip Live/Desplegando, botón "Desplegar en Render" solo con
  commit presente, "Reintentar" ante fallo, link "Abrir app"). El widget (estado done) muestra
  link a la app cuando `deployment.status === "live"`. Los eventos `deploy` del SSE alimentan
  `useCodeGen.deployment` (informativo: NUNCA cambian el status del run). Errores de despliegue
  con CTA: `render_key_missing` → API Keys; `render_github_not_connected` → instrucciones.
- El slot `code` (CodingAgentsTab) exige **proveedor y modelo** (AgentPickerInner + catálogo), igual
  que los agentes de fases.
- Conserva el feedback SSE, estados de espera y cancelación/reintento; no bloquees la interfaz durante generación.
- Una propuesta solo se marca aplicada cuando el backend/persistencia lo confirma.
- Para contenido Mermaid/Markdown, utiliza los parsers/renderers existentes y conserva estados de error.

## Validación manual útil

Verifica navegación entre specs, carga de documento, envío/recepción de chat, una generación autorizada y la reapertura del proyecto para confirmar persistencia.
