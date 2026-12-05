# `frontend/tests/` — Suite de Pruebas Unitarias y de Componentes

Pruebas automatizadas del frontend ejecutadas directamente con **`bun test`** desde `frontend/` (`package.json` no define script `"test"`).

## Alcance
- **Transporte, SSE y Errores:** `auth-transport.test.ts`, `generation-stream.test.ts`, `router-compatibility.test.ts`.
- **Citizen Developer, Traducción y Estructura Documental:** `project-language.test.tsx`, `project-translation.test.ts`, `translation-dialog.test.ts`, `translator-config-dialog.test.ts`, `document-structure.test.ts`, `spec-display.test.ts`, `specs-persistence.test.ts`.
- **Agentes y Codegen:** `agent-configuration.test.tsx`, `assistant-progress.test.ts`, `audit-bug-fixes.test.tsx` (DiffViewer, PField, CodeGenerationWidget y completitud i18n), `codegen-view.test.tsx`, `generated-design.test.ts`.
- **`fixtures/`:** dobles de renderizado controlados (`*-render.tsx`) sin red real.

## Reglas
- No dependas de llamadas de red externas ni claves reales; usa dobles/fixtures de `tests/fixtures/`.
- Ejecuta `bun test && bun run lint && bun run build` tras cambios en componentes, hooks o utilidades.
