# Frontend — Guía para agentes (`frontend/`)

## Responsabilidad y Tecnologías

El directorio `frontend/` aloja la interfaz de usuario interactiva de KOSMO (SDD-PIIF-24-01). Está construido con:

- **Framework y Runtime:** React 19 + TanStack Start, TypeScript y Bun.
- **Enrutamiento:** TanStack Router basado en archivos en `src/routes/`; `routeTree.gen.ts` es generado.
- **Gestión de Estado y Servidor:** TanStack Query (`@tanstack/react-query`) para caché de servidor y estados asíncronos.
- **Estilos:** Tailwind CSS v4 (`@tailwindcss/vite`) y Lucide Icons (sin `@radix-ui/*`).
- **Herramienta de Build:** Vite con recarga de módulos en caliente (HMR).

---

## Estructura de Directorios

```
frontend/
├── AGENTS.md                     # Esta guía técnica
├── src/
│   ├── routes/                   # Enrutamiento basado en archivos (TanStack Router)
│   │   ├── __root.tsx            # Providers globales, widget de codegen y layout
│   │   ├── index.tsx             # Dashboard, workspace y settings por vista
│   │   └── auth.tsx              # Login y registro
│   ├── components/               # Componentes UI reutilizables
│   │   ├── kosmo/                # Vistas de workspace, editores de fase, chat IA, traducción y generación
│   │   └── ui/                   # Wrapper de Toaster (sonner.tsx)
│   ├── hooks/                    # 17 hooks de lógica y estado (use-auth, use-project, use-codegen, use-project-lock, etc.)
│   ├── icons/                    # Iconos locales de proveedores LLM
│   ├── i18n/                     # Internacionalización (es/en)
│   └── lib/                      # Clientes HTTP/SSE, traducción, estructura documental, markdown y storage
├── tests/                        # 15 archivos de prueba (.test.ts/tsx) + fixtures (ejecución vía `bun test`)
├── Dockerfile                    # Target dev (Bun), stage prod-deps (--production) y prod (serve.mjs; Nginx alternativo)
├── serve.mjs                     # Servidor SSR/estático y proxy /api en producción
├── nginx.conf                    # Alternativa Nginx para el target prod
└── package.json                  # Dependencias y scripts de ejecución
```

---

## Cliente HTTP y Manejo de Sesión (`apiClient`)

Todas las comunicaciones con la API de FastAPI pasan a través de `apiClient` (`src/lib/api/client.ts`):

1. **Sesión SPA:** el access token JWT se guarda en `localStorage` (`kosmo_auth_session`) para el flujo SPA.
2. **Refresh en cookie:** el refresh token se entrega en cookie `HttpOnly` (`kosmo_refresh`), rota por versión (`token_version`) y no se persiste en localStorage. Las peticiones usan `credentials: "include"`.
3. **Auto-Refresco Transparente en 401:** `authenticatedFetch` llama a `POST /api/v1/auth/refresh` (sin body si no hay refresh local), actualiza solo el access token y reintenta una vez. Un 401/403 de refresh limpia la sesión.
4. **Manejo de Estado con `useAuth`:** `{ user, session, loading, signOut }`; `signOut` limpia localStorage, caches, singleton de codegen y cookie de refresh.

---

## Modales de Generación y Experiencia Visual Unificada

1. **Fases de Definición de Artefactos (Descubrimiento, Roadmap, Specs, Visión y Requisitos EARS):**
   - Utilizan exclusivamente `AgentWorkingModal` (`src/components/kosmo/workspace/AgentWorkingModal.tsx`).
   - El diálogo presenta un flujo conversacional unificado entre Creador y Revisor en tarjetas de diseño consistentes con la estética de KOSMO.
   - El estado en vivo (`liveStatus`) se integra directamente en la tarjeta activa con indicador animado, sin emplear consolas o terminales negras incrustadas para evitar saltos de interfaz (_layout shifts_).
   - En el paradigma *Citizen Developer*, la UI presenta 3 fases a nivel proyecto (`brief`, `roadmap`, `specs`) y 3 fases a nivel especificación (`overview`, `requirements`, `code`). Las tareas técnicas se generan de forma *headless* en el backend antes de la fase de código.
2. **Fase de Generación de Código (Código):**
   - Utiliza exclusivamente `CodeGenDetailModal` (`src/components/kosmo/workspace/CodeGenDetailModal.tsx`), `CodeGenView` y `CodeGenerationWidget`.
   - La consola técnica y el panel de advertencias/remediaciones corresponden a esta fase, donde KOSMO ejecuta OpenCode persistente (`SqliteSandbox` por defecto o `PostgresSandbox` dual según `CODEGEN_DB_ENGINE` + `SandboxVerifier`) y entrega con advertencias (`warnings`) o estado `push_failed`.

---

## Reglas de Desarrollo para Agentes

1. **No editar archivos generados:** Nunca edites `src/routeTree.gen.ts`. TanStack Router lo genera automáticamente en tiempo de desarrollo al añadir o modificar archivos dentro de `src/routes/`.
2. **Uso de Claves Únicas:** Todo elemento interactivo debe contar con un atributo `id` descriptivo para pruebas automatizadas.
3. **Validación de Código:** Antes de dar por concluida una tarea que afecte TypeScript o JSX, ejecuta:
   ```bash
   bun run lint
   bunx tsc --noEmit
   bun test
   bun run build
   ```

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Prevención de Cross-Site Scripting (XSS) y Sanitización DOMPurify:**
   - _Amenaza:_ Inyección de scripts maliciosos a través de respuestas de agentes LLM, descripciones de módulos, o contenido Markdown renderizado mediante `dangerouslySetInnerHTML`.
   - _Prevención:_ Todo contenido HTML generado a partir de Markdown debe procesarse exclusivamente con `mdToHtml()` (`src/lib/markdown.ts`), el cual ejecuta `DOMPurify.sanitize()` con una lista blanca estricta de elementos y atributos permitidos. Queda terminantemente prohibido incorporar bypasses condicionales que devuelvan HTML sin purificar.
2. **Encabezados HTTP de Seguridad en Servidor Web (`serve.mjs`/`nginx.conf`):**
   - _Amenaza:_ Ataques de Clickjacking, MIME-sniffing, cross-origin data leaks o inyección de recursos no autorizados en producción.
   - _Prevención:_ `serve.mjs` (producción) y `frontend/nginx.conf` (alternativa) aplican:
     - `Content-Security-Policy`: Restringe scripts y estilos a dominios de confianza y orígenes locales.
     - `X-Frame-Options: SAMEORIGIN`: Previene la incrustación del dashboard en iframes externos.
     - `X-Content-Type-Options: nosniff`: Impide que el navegador adivine tipos MIME fuera de los declarados.
     - `Referrer-Policy: strict-origin-when-cross-origin`: Protege la privacidad de las rutas en enlaces externos.
3. **Manejo Seguro de Sesiones y Almacenamiento:**
   - _Amenaza:_ Exfiltración de tokens JWT mediante código de terceros o plugins del navegador.
   - _Prevención:_ el access token solo se envía al origen de la API; el refresh vive en cookie HttpOnly. No se imprimen tokens en consola ni se incluyen en URLs. La CSP no permite `unsafe-eval`; `_serverFn` se bloquea con 404 porque KOSMO no usa server functions.
4. **Constitución y etiquetas:**
   - La Constitución Técnica es un documento `steering` de **solo lectura** por proyecto (Project Settings → Constitution); no hay editor global ni edición manual.
   - Las etiquetas se editan en Project Settings → General; el filtro de etiquetas del listado está oculto por producto.
5. **Autorización GitHub Device Flow:**
   - La conexión usa el código visible y un botón que abre GitHub en una ventana emergente, con polling autenticado en `useGithubOAuth`. La ventana no conserva `opener` y se cierra al finalizar el intento. El backend valida la URL de verificación y mantiene las credenciales; el frontend no recibe tokens GitHub ni usa `postMessage`. Cancela intentos al cambiar usuario/desmontar y respeta intervalos de polling.
