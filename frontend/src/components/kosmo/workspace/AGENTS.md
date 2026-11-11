# `kosmo/workspace` — flujo SDD por proyecto

## Responsabilidad

`Workspace.tsx` y sus colaboradores muestran specs y fases, edición de documentos, chat, propuestas, diseño y diálogos de trabajo de agentes. Esta es la pieza que conecta el usuario con endpoints de generación SSE y datos del proyecto.

## Reglas de flujo

- **Cero mocks**: nunca mostrar contenido simulado. Si falta configuración (agente/API key) o el
  backend falla, se muestra una advertencia con CTAs ("Configurar agente" → Ajustes del proyecto →
  Coding Agents; "Ir a API Keys" → Ajustes globales). No reintroducir `SCRIPTS`/`MOCK_VARIANTS` en
  flujos de generación.
- `AgentWorkingModal` es la interfaz estándar y unificada para las fases asistidas por agentes (`brief`, `roadmap`, `specs`, `overview` y `requirements` vía `streamDiscovery`). Presenta el flujo iterativo de Creador y Revisor en tarjetas de diálogo limpias, con el estado de avance en vivo (`liveStatus`) integrado de forma fluida. Se prohíben terminales o consolas negras incrustadas en este modal para evitar saltos de interfaz (_layout shifts_) y preservar la coherencia visual con el resto de la aplicación.
- En el paradigma *Citizen Developer*, el stepper de la especificación expone 3 fases (`SPEC_DOCS = ["overview", "requirements", "code"]`). Las tareas técnicas se sintetizan de forma *headless* (JIT) en el backend previo a la invocación de OpenCode, garantizando trazabilidad EARS sin sobrecargar cognitivamente al usuario.
- La terminal negra/consola técnica (`CodeGenDetailModal`) es de uso exclusivo y reservado para la fase de Código (`doc_key="code"` / Codegen Runner con contenedor Docker), donde se ejecutan procesos reales del sistema operativo, compilaciones y suites de pruebas CLI. La fase `code` se enruta en `Workspace.startGenerate` al singleton `useCodeGen` (SSE `/codegen/...`); el backend rechaza `doc_key="code"` en el endpoint de fases (400).
- Conserva la navegación por `projectId`, `specId` y fase; no asumas que la primera spec o documento existe.
- `PhaseEditor`, `VibeChat`, `DesignPhaseView` y `CodeGenView` tienen contratos de datos distintos: actualiza su hook/API y tipos de forma coordinada.
- `CodeGenView` genera código real vía `useCodeGen` → `streamCodegenEvents`/`attachCodegenStream`
  (SSE a `/codegen/...`): sin porcentaje de progreso (barra indeterminada). La política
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
    Workspace inicia el run y redirige de inmediato al usuario a la vista de proyectos ("Mis Proyectos" / `HomeView`).
    El widget flotante global continúa streameando el progreso. En las vistas de proyectos y en el
    sidebar (`SidebarProjectRow`/`ProjectTree`), el proyecto en generación muestra un badge ámbar
    pulsante con spinner (`Loader2`), y la navegación hacia el proyecto queda deshabilitada con un
    toast informativo. Si el usuario intenta entrar al workspace por URL o recarga la página (`F5`, `Ctrl+Shift+R`),
    la reanudación automática (`resumeFromServer`) y el guard de ruta lo expulsan inmediatamente a
    "Mis Proyectos", y el backend rechaza cualquier lectura o escritura de documentos con **HTTP 423 Locked**.
  - Con `CODEGEN_LOCK_MODE=read-only`: Workspace muestra banner "Solo lectura", deshabilita
    botones de fase (Descubrimiento, Hoja de Ruta, Especificaciones, Visión, Requerimientos, Diseño, Tareas, Código), save de PhaseEditor/Apollon/Standards (prop `readOnly`), applies de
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
  anteriores están terminadas (código generado). Frontend espejo: `lock.specUnlocked(specId)` →
  editor en `readOnly`, botón de la fase actual deshabilitado con aviso "Termina
  primero la spec anterior" y toast en `startGenerate`; backend: `assert_phase_order` en agents/
  projects/quality_gates (409 `spec_out_of_order`). Con la bandera en `false`, el orden se relaja.
- **ÚNICO punto de generación por fase**: la barra inferior de fases. `CodeGenView` NO tiene
  botones propios de generación (se quitaron "Generar Código"/"Iniciar Generación"): el botón de
  la barra inferior (etiqueta corta de la fase: "Visión", "Requerimientos", "Código", etc., sin prefijo "Generar") pasa por TODO el gating de
  `Workspace.startGenerate` (orden + busy + lock) — no reintroducir botones de generación dentro
  de CodeGenView (se saltarían los guards del front). Los textos de fase son cortos (i18n
  `workspace.*_sub`: "código", "requisitos", "diseño", "tareas", "visión general").
- **Reanudación robusta**: al montar Workspace se llama `resumeFromServer(projectId)` (consulta
  `GET /codegen/runs?project_id=`): si hay un run activo y el estado global está idle, rehidrata y
  reconecta — el widget reaparece incluso tras Ctrl+Shift+R o localStorage limpio.
- **Estado global por proyecto**: el singleton `useCodeGen` puede traer el snapshot de OTRO
  proyecto (p.ej. tras borrar uno y crear otro). Al montar Workspace, si el estado global no está
  en `generating` y su `projectId` difiere del actual → `resetState()` (limpia el snapshot).
  Además, `CodeGenView` muestra datos del run SOLO si `runProjectId === projectId`
  (`isThisProject`): un proyecto nuevo nunca muestra commit/repo/estado de un proyecto borrado.
  Un run ACTIVO de otro proyecto se conserva (el widget global debe seguir streameando).
- `CodeGenerationWidget`/`CodeGenDetailModal` se montan GLOBALES en `src/routes/__root.tsx`
  (visibles en cualquier vista; NO montarlos de nuevo en Workspace u otras páginas). Muestran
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
- El slot `code` (CodingAgentsTab) exige **proveedor y modelo** (AgentPickerInner + catálogo), igual
  que los agentes de fases.
- Conserva el feedback SSE, estados de espera y cancelación/reintento; no bloquees la interfaz durante generación.
- Una propuesta solo se marca aplicada cuando el backend/persistencia lo confirma.
- Para contenido Mermaid/Markdown, utiliza los parsers/renderers existentes y conserva estados de error.
- El filtro de etiquetas del listado de proyectos está oculto por producto; las etiquetas siguen editándose en Project Settings → General.
- El stream de codegen limita reconexiones (máximo 5) y trata 4xx/auth como terminal; el chat aborta al desmontar y un EOF sin `complete`/`error` se reporta como error.

## Validación manual útil

Verifica navegación entre specs, carga de documento, envío/recepción de chat, una generación autorizada y la reapertura del proyecto para confirmar persistencia.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización Estricta de Chat y Propuestas (`VibeChat.tsx`):**
   - _Amenaza:_ Ejecución de scripts maliciosos (XSS reflejado o almacenado) a través de respuestas generadas por agentes o payloads inyectados en propuestas (`ProposalData`). Históricamente existía un bypass que retornaba texto crudo si comenzaba con `<`.
   - _Prevención:_ Se eliminó cualquier excepción de texto crudo en `formatChatMessage`. Todo mensaje se formatea con `mdToHtml()` y se pasa por `DOMPurify.sanitize()`. Si el parser falla, se ejecuta `escapeHtml()` transformando caracteres reservados en entidades HTML seguras (`&lt;`, `&gt;`).
2. **Aislamiento de Estado ante Respuestas 404 (Anti-IDOR):**
   - _Amenaza:_ Retención de datos confidenciales o artefactos de un proyecto en memoria al intentar navegar hacia un proyecto no autorizado.
   - _Prevención:_ Si el backend responde 404 al consultar un documento o spec, `Workspace` limpia el estado local de propuestas, cierra modales de auditoría y redirige a la vista de proyectos.
3. **Respeto a Cuotas de Rate Limiting en la UI:**
   - _Amenaza:_ Reintentos automáticos continuos en bucle cuando un endpoint devuelve 429.
   - _Prevención:_ Los disparadores de generación por SSE y chat capturan el código 429 y deshabilitan temporalmente el botón de envío indicando el tiempo de espera retornado por el servidor (`Retry-After`).
4. **Sanitización Total sin Bypass en Diffs y Auditorías (`DiffViewerModal.tsx`, `ArchitecturalAuditModal.tsx`):**
   - _Prevención XSS:_ El HTML de documentos se sanea con DOMPurify antes de insertarse. En `DiffViewerModal` la barra de acciones y los textos de `section/detail` se construyen con APIs DOM (`createElement`, `textContent`, `title`), no con `innerHTML` interpolando datos del LLM. Nunca devuelvas HTML crudo sin sanear.
5. **Aplicación de propuestas y errores:**
   - Una propuesta solo se marca aplicada después de que el PUT principal y los downstream terminen correctamente. Si falla el principal, no se aplican downstream ni se marca `generated`. El chat no debe marcar `applied` de forma optimista.
6. **Internacionalización y Manejo Uniforme de Errores de Codegen (`CodeGenView.tsx`):**
   - _Localización:_ Todos los errores de ejecución (`lastErrorCode`) se resuelven contra el diccionario de traducción `codegen.errors.*` tanto en español como en inglés, evitando textos crudos en inglés para los usuarios hispanohablantes.

## Resultado durable y publicación

`CodeGenView` consulta `useCodegenResult` por usuario/proyecto/spec; el singleton
solo aporta datos cuando coinciden proyecto y spec. Código local sin commit muestra
"Publicar código en GitHub", que usa `publishOnly` en `useCodeGen`, sin generar de
nuevo ni consumir IA. Un commit confirmado habilita Render y sobrevive recargas.
La publicación exige conexión GitHub y repositorio; el backend revalida permisos,
archivos y exclusión mutua.
