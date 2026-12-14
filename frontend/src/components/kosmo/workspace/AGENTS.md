# `kosmo/workspace` — flujo SDD por proyecto

## Responsabilidad

`Workspace.tsx` y sus colaboradores (`SpecsOverview.tsx`, `PhaseEditor.tsx`, `DesignPhaseView.tsx`, `ApollonDesignEditor.tsx`, `CodeGenView.tsx`, `VibeChat.tsx`, `AgentWorkingModal.tsx`, `ClarifyModal.tsx`, `AnalyzeReportModal.tsx`, `ArchitecturalAuditModal.tsx`, `ChecklistPanel.tsx`, `DocumentStructureModal.tsx`, `DiffViewerModal.tsx`, `ApplyingProposalModal.tsx`, `DocOutline.tsx`, `CodeGenerationWidget.tsx`, `CodeGenDetailModal.tsx`) conectan al usuario con los endpoints SSE y datos del proyecto.

```mermaid
flowchart TD
    WS["Workspace.tsx"] --> GL["Fases Proyecto: brief, roadmap, specs (SpecsOverview)"]
    WS --> SP["Fases Spec activas: overview, requirements, code (CodeGenView)"]
    WS --> CH["VibeChat -> ClarifyModal / AnalyzeReportModal / ChecklistPanel / DiffViewerModal / ApplyingProposalModal"]
    SP -->|"useCodeGen SSE"| CW["CodeGenerationWidget + CodeGenDetailModal (en __root.tsx)"]
```

## Reglas de flujo

- **Cero mocks**: nunca mostrar contenido simulado. Si falta configuración (agente/API key) o el
  backend falla, se muestra una advertencia con CTAs ("Configurar agente" → Ajustes del proyecto →
  Coding Agents; "Ir a API Keys" → Ajustes globales). No reintroducir `SCRIPTS`/`MOCK_VARIANTS` en
  flujos de generación.
- `AgentWorkingModal` es la interfaz estándar y unificada para las fases asistidas por agentes (`brief`, `roadmap`, `specs`, `overview` y `requirements` vía `streamDiscovery`). Presenta el flujo iterativo de Creador y Revisor en tarjetas de diálogo limpias, con el estado de avance en vivo (`liveStatus`) integrado de forma fluida. Se prohíben terminales o consolas negras incrustadas en este modal para evitar saltos de interfaz (_layout shifts_) y preservar la coherencia visual con el resto de la aplicación.
- En el paradigma *Citizen Developer*, el stepper de la especificación expone 3 fases (`SPEC_DOCS = ["overview", "requirements", "code"]`). Las tareas técnicas se sintetizan de forma *headless* (JIT) en el backend previo a la invocación de OpenCode, garantizando trazabilidad EARS sin sobrecargar cognitivamente al usuario.
- La terminal negra/consola técnica (`CodeGenDetailModal`) es de uso exclusivo y reservado para la fase de Código (`doc_key="code"` / Codegen Runner con contenedor Docker), donde se ejecutan procesos reales del sistema operativo, compilaciones y suites de pruebas CLI. La fase `code` se enruta en `Workspace.startGenerate` al registro `useCodeGen` (SSE `/codegen/...`); el backend rechaza `doc_key="code"` en el endpoint de fases (400).
- Conserva la navegación por `projectId`, `specId` y fase; no asumas que la primera spec o documento existe.
- `PhaseEditor`, `VibeChat`, `DesignPhaseView` y `CodeGenView` tienen contratos de datos distintos: actualiza su hook/API y tipos de forma coordinada.
- `CodeGenView` genera código real vía `useCodeGen` → `streamCodegenEvents`/`attachCodegenStream`
  (SSE a `/codegen/...`): sin porcentaje de progreso (barra indeterminada). En estado inicial (`showReadyState`, sin run activo, resultado ni error/falta de GitHub) muestra una tarjeta limpia orientada a *Citizen Developer* con guía en 3 pasos usando el término **"apartado"** (`es.json` / `en.json` **"section"**), y un acordeón `<details>` colapsado por defecto con el **Stack tecnológico** (`techStackTitle`) para consulta de TI, sin exponer retención de archivos ni nivel de verificación. La política
  (retention/sync_github/level) la define el sistema (`useCodegenSettings`) — NO hay toggles de
  retención/GitHub en la UI. Si `sync_github=true` y falta cuenta de GitHub o repo → banner ámbar de advertencia
  con CTAs (Conectar GitHub / Vincular repositorio); si `sync_github=false` (modo local), el banner se omite por completo
  y se omiten errores de repositorio. El banner SOLO se muestra cuando `useProjectGithub`
  ya cargó (`isLoading`/`keysLoading` en false) — nunca flashes de "no vinculado" durante la
  re-hidratación tras recargar. El bloqueo real lo impone el preflight del
  backend. Errores con CTAs específicos (`llm_key_missing`→API Keys,
  `agent_code_not_configured`→Coding Agents, `github_repo_missing`→Repository,
  `github_not_linked`→API Keys/Integraciones, `github_push_failed`→Repository/GitHub). No reintroduzcas URLs
  hardcodeadas de localhost ni bloques con rutas del servidor.
- **Integridad durante codegen y Modo Bloqueante** (`CODEGEN_LOCK_MODE`, default: `blocking`):
  - Con `CODEGEN_LOCK_MODE=blocking`: al iniciar la generación de código (`target.doc === "code"`),
    Workspace inicia el run y llama a `onHome()` para salir a `HomeView` (`routes/index.tsx` expulsa además a `my-workspace` si se intenta entrar por URL/recarga).
    El widget flotante global continúa streameando el progreso (y `Workspace.tsx` no llama a `clearSelection()` al cambiar de proyecto para mantener visible el widget hasta cerrarlo con `X`). En las vistas de proyectos y en el
    sidebar (`SidebarProjectRow`/`ProjectTree`), el proyecto en generación muestra un badge ámbar
    pulsante con spinner (`Loader2`), y la navegación hacia el proyecto queda deshabilitada con un
    toast informativo. Si el usuario intenta entrar al workspace por URL o recarga la página (`F5`, `Ctrl+Shift+R`),
    la reanudación automática (`resumeFromServer`) y el guard de ruta lo expulsan inmediatamente a
    "Mis Proyectos", y el backend rechaza cualquier lectura o escritura de documentos con **HTTP 423 Locked**.
  - Con `CODEGEN_LOCK_MODE=read-only`: Workspace muestra banner "Solo lectura", deshabilita
    botones de fase activos (Descubrimiento, Hoja de Ruta, Especificaciones, Visión, Requerimientos, Código; Diseño y Tareas quedan ocultos en el flujo Citizen Developer), save de PhaseEditor/Apollon/Standards (prop `readOnly`), applies de
    VibeChat/Clarify/Analyze/Checklist (prop `applyDisabled`), "Regenerar specs" y el Pull del panel Git.
    Reglas (espejo de `codegen/lock.py`, autoridad = backend): globales bloqueados; spec bloqueada si es la del run,
    upstream, o implementada; specs no generadas → crear/editar permitido.
  - Además, `CodeGenView` por spec muestra: En curso / "Código generado" / botón **"Ir a la siguiente spec"** (cuando la
    spec está implementada y hay una siguiente; estado derivado del servidor → sobrevive recargas).
- **Orden de generación**: solo se puede generar la PRIMERA spec no implementada por `position`
  (`startGenerate` bloquea con toast y el backend con `spec_out_of_order`); un segundo intento con
  run activo se rechaza con `project_busy` (nunca cola silenciosa).
- **Orden spec-por-spec de FASES** (`CODEGEN_STRICT_SPEC_ORDER`, default true): las fases de una
  spec (overview/requirements/code, así como los artefactos heredados design/tasks) solo se generan/editan cuando TODAS las specs
  anteriores están terminadas (código generado). Frontend espejo: `lock.specUnlocked(specId)` en `Workspace.tsx` (editor en `readOnly`, botón deshabilitado con aviso `"Termina primero la spec anterior"` y toast en `startGenerate`), `isSpecPhaseUnlockedFor` en `ProjectTree` (`common.tsx`) y `isSpecOrderUnlocked` en `SpecsOverview.tsx` (tarjetas y `Visión` bloqueadas con candado y `cursor-not-allowed`); además las carpetas de specs en `ProjectTree` inician **colapsadas por defecto** (`openSpecs[s.id] ?? false`). Backend: `assert_phase_order` en agents/projects/quality_gates (`409 spec_out_of_order`, incluyendo `/chat` y `/chat/stream` con `spec_id`). Con la bandera en `false`, el orden se relaja.
- **Trigger de Git en header oculto**: `Workspace.tsx` mantiene `GitPanelModal` cuando `gitOpen` está activo, pero no expone botón de Git en la barra superior de fase.
- **ÚNICO punto de generación por fase**: la barra inferior de fases. `CodeGenView` NO tiene
  botones propios de generación (se quitaron "Generar Código"/"Iniciar Generación"): el botón de
  la barra inferior (etiqueta con prefijo: "Generar Visión", "Generar Requerimientos", "Generar Código", etc.) pasa por TODO el gating de
  `Workspace.startGenerate` (orden + busy + lock) — no reintroducir botones de generación dentro
  de CodeGenView (se saltarían los guards del front). Los textos de subtítulo por fase (`workspace.*_sub`) muestran descripciones breves en `es.json` (excepto `design_sub` y `tasks_sub`).
- **Reanudación robusta**: al montar Workspace se llama `resumeFromServer(projectId)` (consulta
  `GET /codegen/runs`): rehidrata TODOS los runs activos, selecciona el del proyecto actual si
  existe y reconecta cada stream — el widget reaparece incluso tras Ctrl+Shift+R o localStorage
  limpio, incluyendo dos generaciones concurrentes.
- **Registro multi-run**: `useCodeGen` mantiene hasta dos runs activos por usuario, uno por
  proyecto. `CodeGenView` selecciona el run que coincide con `projectId`/`specId`; el widget
  muestra un contador `Generando (N)` y permite alternar entre runs sin abortar los demás.
  Un run de otro proyecto nunca contamina el commit/repo/estado mostrado en la vista actual.
- `CodeGenerationWidget`/`CodeGenDetailModal` se montan GLOBALES en `src/routes/__root.tsx`
  (visibles en cualquier vista; NO montarlos de nuevo en Workspace u otras páginas). `CodeGenerationWidget` se oculta únicamente cuando `!widgetOpen`. Muestran
  SOLO datos reales del run (fases, logs del terminal, tools, `files_count`/commit/duración,
  estado de despliegue, errores). El hook `useDeployment` se activa condicionalmente solo si el
  widget está abierto o en ejecución (`enabled: isWidgetActive`), evitando consultas de red en segundo plano cuando está cerrado.
  Prohibido reintroducir porcentajes, árboles de salida falsos,
  rutas del workspace o tarjetas de stack hardcodeadas.
- **Despliegue (Render Blueprint, sin API key)**: la card de completado de `CodeGenView`
  muestra el estado vía `useDeployment` — botón "Desplegar en Render" abre el 1-Click
  (`deploy_url`) y marca `awaiting_blueprint`; el usuario completa el wizard de Render y
  **confirma/pega la URL** (pre-llenada con `expected_urls.web`) → estado `live` → "Abrir app"
  y el botón desaparece. El widget (estado done) muestra link a la app si `live` y aviso si
  `awaiting_blueprint`. El panel Git muestra "Render"/"Pendiente"/"App" con las mismas reglas.
  Los pushes siguientes re-despliegan solos en Render (no hay polling ni eventos de deploy en
  el SSE). Prohibido reintroducir CTAs de API key de Render.
- El slot `code` (CodingAgentsTab / `AgentConfigCard` con `filterOpenCode`) exige **proveedor y modelo** filtrados por `catalogEntryForSlot` (`opencode_models` / `opencode_default_model`), igual
  que los agentes de fases.
- Conserva el feedback SSE, estados de espera y cancelación/reintento; no bloquees la interfaz durante generación.
- Una propuesta solo se marca aplicada cuando el backend/persistencia lo confirma.
- Para contenido Markdown/UML, usa `mdToHtml()`/`DOMPurify` y `ApollonDesignEditor.tsx` (no existe renderer Mermaid).
- `DocumentStructureModal.tsx` apoya la validación de estructura documental al importar/editar documentos.
- En `CodeGenView.tsx`, la regeneración incremental basada en cambios de especificaciones consume la elegibilidad SSOT del backend (`specEligibility`): solo se habilita en la `active_frontier` cuando hay cambios pendientes en `overview` o `requirements` (lanzando `mode="regenerate"` vía `/generate/stream`), muestra enlace rápido a la spec frontera en specs superadas y ofrece reintento directo ante `insufficient_balance`; `"Publicar código en GitHub"` usa `publishOnly`. Además maneja estado `push_failed`, errores de saldo insuficiente (`402`) y advertencias de entrega (`warnings`), traduciéndolas a resúmenes amigables para *Citizen Developer* mediante `summarizeCitizenWarnings(warnings, t)` (`codegen.warningSummary.*`) con el detalle técnico colapsado bajo `<details>` (`"Ver detalle técnico"`).
- El filtro de etiquetas del listado de proyectos está oculto por producto; las etiquetas siguen editándose en Project Settings → General.
- El stream de codegen limita reconexiones (máximo 5) y trata 4xx/auth como terminal; el chat aborta al desmontar y un EOF sin `complete`/`error` se reporta como error.

## Validación manual útil

Verifica navegación entre specs, carga de documento, envío/recepción de chat, una generación autorizada y la reapertura del proyecto para confirmar persistencia.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización Estricta de Chat y Propuestas (`VibeChat.tsx`):**
   - _Amenaza:_ Ejecución de scripts maliciosos (XSS reflejado o almacenado) a través de respuestas generadas por agentes o payloads inyectados en propuestas (`ProposalData`). Históricamente existía un bypass que retornaba texto crudo si comenzaba con `<`.
   - _Prevención:_ Se eliminó cualquier excepción de texto crudo en `formatChatMessage`. Todo mensaje se formatea con `mdToHtml()` y se pasa por `DOMPurify.sanitize()`. Si el parser falla, se ejecuta `escapeHtml()` transformando caracteres reservados en entidades HTML seguras (`&lt;`, `&gt;`).
2. **Aislamiento ante 404 / 423 (Anti-IDOR / Bloqueo Codegen):**
   - _Amenaza:_ Acceso a proyectos ajenos (`404`) o edición concurrente durante generación activa (`423`).
   - _Prevención:_ `Workspace`, `GitPanelModal` y `StandardsTab` consumen `useProjectLock` (mientras `MyWorkspaceView` usa `useCodeGen` y `useCodegenSettings`) y el guard de `routes/index.tsx` expulsa al listado de proyectos cuando hay generación bloqueante; `Workspace.tsx` no implementa redirección automática genérica con toast ante 404 en subconsultas.
3. **Respeto a Cuotas de Rate Limiting en la UI:**
   - _Amenaza:_ Reintentos automáticos en bucle ante `429`.
   - _Prevención:_ `transport.ts` y `use-github-oauth.ts` leen `Retry-After`; `VibeChat.tsx` y `AgentWorkingModal.tsx` no deshabilitan automáticamente botones con cuenta regresiva global `Retry-After` ante `429` y propagan el error estándar.
4. **Sanitización Total sin Bypass en Diffs y Auditorías (`DiffViewerModal.tsx`, `ArchitecturalAuditModal.tsx`):**
   - _Prevención XSS:_ El HTML de documentos se sanea con DOMPurify antes de insertarse. En `DiffViewerModal` la barra de acciones y los textos de `section/detail` se construyen con APIs DOM (`createElement`, `textContent`, `title`), no con `innerHTML` interpolando datos del LLM. Nunca devuelvas HTML crudo sin sanear.
5. **Aplicación de propuestas y errores:**
   - Una propuesta solo se marca aplicada después de que el PUT principal y los downstream terminen correctamente. Si falla el principal, no se aplican downstream ni se marca `generated`. El chat no debe marcar `applied` de forma optimista.
6. **Internacionalización y Manejo Uniforme de Errores de Codegen (`CodeGenView.tsx`):**
   - _Localización:_ Todos los errores de ejecución (`lastErrorCode`) se resuelven contra el diccionario de traducción `codegen.errors.*` tanto en español como en inglés, evitando textos crudos en inglés para los usuarios hispanohablantes.

## Resultado durable y publicación

`CodeGenView` consulta `useCodegenResult` por usuario/proyecto/spec (y reacciona al evento `kosmo:refresh-generated`); el registro
multi-run solo aporta datos cuando coinciden proyecto y spec. Código local sin commit muestra
"Publicar código en GitHub", que usa `publishOnly` en `useCodeGen`, sin generar de
nuevo ni consumir IA. Un commit confirmado habilita Render y sobrevive recargas.
La publicación exige conexión GitHub y repositorio; el backend revalida permisos,
archivos y exclusión mutua.
