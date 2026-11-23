# `frontend/src` — aplicación cliente

## Arquitectura

`start.ts`, `server.ts`, `error-capture.ts` y `error-page.ts` inicializan TanStack Start y captura de errores. `router.tsx` y `routes/` definen la navegación (`__root.tsx` + `index.tsx` con guard de autenticación/codegen + `auth.tsx`). La UI de producto vive en `components/kosmo`, los iconos de proveedores en `icons/`, los hooks en `hooks/`, y los tipos/clientes HTTP/SSE en `lib/`.

## Flujo principal

El usuario inicia sesión, entra a sus proyectos y usa `Workspace` para navegar fases SDD, editar documentos, traducir proyectos (`ProjectTranslationModal`), conversar con agentes, aceptar propuestas y configurar proveedores. El frontend envía el access token al backend para rutas protegidas; el refresh rota en cookie HttpOnly y las peticiones usan `credentials: "include"`. Consume SSE para agentes, traducción (`streamTranslation`) y codegen.

```mermaid
flowchart LR
    RT["routes/{__root,index,auth}.tsx"] --> VW["views/ & workspace/"]
    VW --> HK["hooks/ (Query + Auth + Locks + SSE)"]
    HK --> API["lib/api/{client,transport,api,generation-stream}.ts"]
    API --> BE["Backend REST / SSE"]
```

## Reglas

- No pongas lógica de negocio/persistencia dentro de componentes de vista; extráela a hook/cliente tipado.
- Conserva los query keys e invalidaciones de React Query: son parte de la coherencia entre modales, editores y vistas.
- Nunca derives una propuesta aplicada únicamente de chat o estado local: vuelve a consultar/persistir la fuente de verdad.
- Consulta la guía del subdirectorio más cercano antes de modificarlo.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización de Salidas y Prevención de DOM-XSS:**
   - _Amenaza:_ Inyección de scripts y vectores de ejecución mediante contenido Markdown enriquecido generado por LLMs o introducido por usuarios.
   - _Prevención:_ Markdown y chat pasan por `sanitizeHtml()`/`mdToHtml()`. `DiffViewerModal` no interpola datos del LLM en `innerHTML`: la barra de acciones se crea con APIs DOM y `textContent`. No hay bypass de HTML crudo.
2. **Resiliencia ante Respuestas 404 y Bloqueos 423 (Anti-IDOR / Codegen Lock):**
   - _Amenaza:_ Exposición de información mediante URLs manipuladas o edición de documentos mientras codegen corre.
   - _Prevención:_ El backend responde `404` ante proyectos ajenos e HTTP `423 Locked` (`project_blocked_generating`) cuando `CODEGEN_LOCK_MODE=blocking`. La vista de proyectos/workspace maneja errores visibles y bloquea la entrada al proyecto en generación.
3. **Manejo de Limitación de Tasa (`Retry-After` / HTTP 429):**
   - _Amenaza:_ Bucles de reintento al exceder cuotas (`10-60 req/min`, traducción `5/min`).
   - _Prevención:_ `transport.ts` (`retryAfterSeconds`) y `use-github-oauth.ts` leen `Retry-After` en 429/polling; los botones de chat/agentes no deshabilitan automáticamente con cuenta regresiva global y dependen del feedback de error estándar del cliente.
