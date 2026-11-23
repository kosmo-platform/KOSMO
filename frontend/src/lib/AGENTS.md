# `src/lib` — contratos y utilidades de cliente

Aquí viven tipos (`types.ts`), constantes (`constants.ts`), transporte API (`api/`), almacenamiento (`storage.ts`), Markdown (`markdown.ts`), parser Apollon (`apollon-parser.ts`), traducción/idioma (`translation.ts`, `spec-labels.ts`), estructura y contexto documental (`document-structure.ts`, `project-documents.ts`, `specs-markdown.ts`, `generated-design.ts`, `assistant-progress.ts`), formateo y reporte de errores (`error-formatter.ts`, `error-capture.ts`, `error-page.ts`, `lovable-error-reporting.ts`) y utilidades (`utils.ts`).

## Reglas

- La URL base, headers, serialización y tratamiento de errores HTTP se centralizan en `lib/api/`.
- Mantén tipos compartidos congruentes con los esquemas Pydantic y respuestas reales; no uses `any` para ocultar desalineamientos.
- Sanitiza/renderiza Markdown de forma segura y no conviertas contenido de usuario/agente en HTML ejecutable.
- Cero datos mock en flujos reales (el antiguo `mock-data.ts` fue eliminado; solo persisten claves `kosmo.mock.*` legacy en `use-project.ts`, `generated-design.ts`, `Workspace.tsx`, `PhaseEditor.tsx` y componentes relacionados para caché/estado local).

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización Cero-Confianza en Markdown (`markdown.ts`):**
   - _Amenaza:_ XSS vía Markdown/HTML de agentes o propuestas.
   - _Prevención:_ `sanitizeHtml()` aplica DOMPurify en cliente. En SSR devuelve el HTML tal cual; no renderices contenido de usuario por SSR sin un sanitizador de servidor. `DiffViewerModal` no interpola datos del LLM en `innerHTML`: construye la barra con APIs DOM seguras.
2. **Cliente HTTP Seguro (`api/client.ts`):**
   - _Amenaza:_ Exposición accidental de tokens JWT en URLs o cabeceras maliciosas.
   - _Prevención:_ `apiClient` inyecta `Authorization: Bearer <token>` exclusivamente en peticiones al origen base del backend. Procesa respuestas `HTTP 429` extrayendo el encabezado `Retry-After` y lanza errores tipados para que la interfaz notifique al usuario sin entrar en bucles de reintentos infinitos.
3. **Cancelación Segura de Lectores de Flujo (`api/api.ts`):**
   - _Amenaza:_ Fuga de memoria y retención indefinida de conexiones HTTP/SSE cuando el usuario navega fuera de la vista o cancela la generación en progreso.
   - _Prevención:_ Los lectores `response.body.getReader()` se limpian de forma determinista mediante `try ... finally { await reader.cancel(); reader.releaseLock(); }`.
