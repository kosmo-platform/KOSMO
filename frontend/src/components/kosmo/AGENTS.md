# `components/kosmo` — interfaz de producto

Este árbol implementa la experiencia SDD-PIIF: vistas de aplicación, configuración, agentes, workspace, diálogos y utilidades compartidas.

## Subáreas

```mermaid
flowchart TD
    K["kosmo/ + barrels {agents,common,views,workspace}.tsx"] --> V["views/ (Home, MyWorkspace, NewProject, Settings, Profile, About)"]
    K --> W["workspace/ (Workspace, SpecsOverview, PhaseEditor, CodeGenView, VibeChat, Modales)"]
    K --> A["agents/ (FlowCanvas, CodingAgentsTab, ChatConfigCard, ModelSelector, Monitoring)"]
    K --> S["settings/ (WorkspaceGeneral, ProjectGeneral, Standards [solo lectura], ApiKeys, GitHub)"]
    K --> M["modals/ (GitPanelModal, ProjectTranslationModal, TranslationDialogView, ProjectDangerZone)"]
    K --> C["common/ (LanguageFlag, ProjectLanguageField, ProjectDescriptionEditor) + common.tsx"]
```

- `views/`: pantallas de alto nivel.
- `workspace/`: flujo por proyecto/spec, documentos, chat, diseño Apollon (`@tumaet/apollon`) y generación de código.
- `agents/`: configuración de proveedor/modelo por fase, traductor, slot `chat` y monitoreo (sin edición de prompts).
- `settings/`: claves de proveedor, idioma/tema de UI, constitución (`StandardsTab` en solo lectura) y ajustes del proyecto.
- `modals/`: operaciones modales de GitHub (`GitPanelModal`), zona de peligro (`ProjectDangerZone`) y traducción de proyecto (`ProjectTranslationModal`, `TranslationDialogView`).
- `common/` y `common.tsx`: piezas compartidas (`ProjectTree` con specs colapsadas por defecto y bloqueo estricto `isSpecOrderUnlocked`/`isSpecPhaseUnlockedFor`, `ProjectDescriptionEditor`, toasts, confirmaciones y selector de idioma/banderas). No existe `MermaidRenderer`.

## Reglas

- Mantén cada responsabilidad en su área; no conviertas un modal en un estado global si su contexto es local.
- Las acciones destructivas o externas necesitan confirmación, estados pendientes y errores visibles.
- Todos los textos nuevos deben ser traducibles y los datos pasan por hooks/cliente tipado.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Protección en Modales y Diálogos de Ajustes (`settings/`, `modals/`):**
   - _Amenaza:_ Revelación accidental o no autorizada de claves secretas de API keys de LLM o credenciales Git.
   - _Prevención:_ Las interfaces de `Settings` muestran las claves permanentemente enmascaradas con puntos (`••••`). La visualización en texto plano (`/reveal`) exige confirmación manual explícita con advertencia al usuario y captura defensiva de cuotas de rate limiting (10 req/min).
2. **Sanitización de Markdown y Diagramas UML:**
   - _Amenaza:_ Inyección de código script malicioso a través de contenido generado por LLMs.
   - _Prevención:_ Todo HTML derivado de Markdown usa `mdToHtml()`/`DOMPurify` (`src/lib/markdown.ts`), y el diseño de clases usa el editor UML estructurado `@tumaet/apollon` (`ApollonDesignEditor.tsx`).

---

## Estado actual de producto

- La Constitución Técnica (`steering`) es un documento de **solo lectura** por proyecto (`StandardsTab` en Project Settings → Constitution); no hay tab global ni editor.
- Las etiquetas se editan en Project Settings → General (con guardado explícito y bloqueo de `name`/`description` una vez iniciada la generación). El filtro “Todas las etiquetas” del listado está oculto.
- El refresh token vive en cookie HttpOnly; el access token sigue en `localStorage` para el flujo SPA.
