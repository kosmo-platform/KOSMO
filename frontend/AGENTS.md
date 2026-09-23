# Frontend — Guía para agentes (`frontend/`)

## Responsabilidad y Tecnologías

El directorio `frontend/` aloja la interfaz de usuario interactiva de KOSMO (SDD-PIIF-24-01). Está construido con:
- **Framework y Runtime:** React 19 con TypeScript y Bun como gestor de paquetes de alto rendimiento.
- **Enrutamiento:** TanStack Router (enrutamiento seguro basado en el árbol de archivos `src/routes/`).
- **Gestión de Estado y Servidor:** TanStack Query (`@tanstack/react-query`) para caché de servidor y estados asíncronos.
- **Estilos:** Vanilla CSS / Tailwind CSS con componentes UI accesibles tipo Radix UI / Lucide Icons.
- **Herramienta de Build:** Vite con recarga de módulos en caliente (HMR).

---

## Estructura de Directorios

```
frontend/
├── AGENTS.md                     # Esta guía técnica
├── src/
│   ├── routes/                   # Enrutamiento basado en archivos (TanStack Router)
│   │   ├── __root.tsx            # Contenedor raíz, providers globales y layout base
│   │   ├── index.tsx             # Dashboard principal / portafolio de proyectos
│   │   ├── auth.tsx              # Vista de acceso unificada (Login y Registro)
│   │   ├── projects/             # Vistas de creación y configuración de proyectos
│   │   └── workspace.$projectId.tsx # Editor interactivo por fases (SDD Workspace)
│   ├── components/               # Componentes UI reutilizables
│   │   ├── kosmo/                # Vistas de workspace, editores de fase, chat IA y diagramas
│   │   └── ui/                   # Primitivas accesibles (botones, modales, formularios)
│   ├── hooks/                    # Hooks personalizados de lógica y estado
│   │   ├── use-auth.tsx          # Hook y contexto de autenticación agnóstica
│   │   ├── use-project.ts        # Operaciones CRUD sobre proyectos y specs
│   │   └── use-codegen.ts        # Estado de generación de código y streaming
│   ├── integrations/             # Clientes de integración externa
│   │   └── supabase/             # Cliente Supabase (resiliente para modo local/nube)
│   └── lib/
│       ├── api/client.ts         # Cliente HTTP centralizado (apiClient)
│       └── storage.ts            # Utilidades de almacenamiento local
├── Dockerfile                    # Multi-stage Dockerfile (target dev con Bun / target prod con Nginx)
├── nginx.conf                    # Configuración optimizada de Nginx para modo producción
└── package.json                  # Dependencias y scripts de ejecución
```

---

## Cliente HTTP y Manejo de Sesión (`apiClient`)

Todas las comunicaciones con la API de FastAPI pasan a través de `apiClient` (`src/lib/api/client.ts`):

1. **Inyección de Token Automática:**  
   `apiClient` busca automáticamente el token JWT activo en la memoria de la sesión o en `localStorage.getItem("kosmo_auth_session")`.
2. **Auto-Refresco Transparente en 401:**  
   Si el backend responde con `401 Unauthorized`:
   - Intenta renovar la sesión llamando a `POST /api/v1/auth/refresh` con el `refresh_token` local.
   - Si tiene éxito, actualiza el almacenamiento local y reintenta la petición original de forma transparente para el usuario.
   - Si falla, delega en el refresco de Supabase si estuviese configurado.
3. **Manejo de Estado con `useAuth`:**  
   Provee `{ user, session, loading, signOut }`. Funciona de forma idéntica tanto si el usuario inició sesión mediante autenticación local como si lo hizo mediante Supabase.

---

## Reglas de Desarrollo para Agentes

1. **No editar archivos generados:** Nunca edites `src/routeTree.gen.ts`. TanStack Router lo genera automáticamente en tiempo de desarrollo al añadir o modificar archivos dentro de `src/routes/`.
2. **Uso de Claves Únicas:** Todo elemento interactivo debe contar con un atributo `id` descriptivo para pruebas automatizadas.
3. **Validación de Código:** Antes de dar por concluida una tarea que afecte TypeScript o JSX, ejecuta:
   ```bash
   bun run lint
   bun run build
   ```

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Prevención de Cross-Site Scripting (XSS) y Sanitización DOMPurify:**
   - *Amenaza:* Inyección de scripts maliciosos a través de respuestas de agentes LLM, descripciones de módulos, o contenido Markdown renderizado mediante `dangerouslySetInnerHTML`.
   - *Prevención:* Todo contenido HTML generado a partir de Markdown debe procesarse exclusivamente con `mdToHtml()` (`src/lib/markdown.ts`), el cual ejecuta `DOMPurify.sanitize()` con una lista blanca estricta de elementos y atributos permitidos. Queda terminantemente prohibido incorporar bypasses condicionales que devuelvan HTML sin purificar.
2. **Encabezados HTTP de Seguridad en Servidor Web (`nginx.conf`):**
   - *Amenaza:* Ataques de Clickjacking, MIME-sniffing, cross-origin data leaks o inyección de recursos no autorizados en producción.
   - *Prevención:* La configuración de Nginx en `frontend/nginx.conf` aplica en todas las respuestas los encabezados:
     - `Content-Security-Policy`: Restringe scripts y estilos a dominios de confianza y orígenes locales.
     - `X-Frame-Options: SAMEORIGIN`: Previene la incrustación del dashboard en iframes externos.
     - `X-Content-Type-Options: nosniff`: Impide que el navegador adivine tipos MIME fuera de los declarados.
     - `Referrer-Policy: strict-origin-when-cross-origin`: Protege la privacidad de las rutas en enlaces externos.
3. **Manejo Seguro de Sesiones y Almacenamiento:**
   - *Amenaza:* Exfiltración de tokens JWT mediante código de terceros o plugins del navegador.
   - *Prevención:* `apiClient` maneja los tokens en memoria y en almacenamiento local de forma estrictamente acotada a la API de KOSMO. Los tokens nunca se imprimen en consola ni se incluyen en parámetros de búsqueda en la barra de direcciones URL.
4. **Validación de Origen en Comunicaciones PostMessage:**
   - *Amenaza:* Intercepción o falsificación de eventos de autenticación OAuth emergente (`KOSMO_GITHUB_OAUTH_SUCCESS`) por parte de sitios maliciosos en la misma pestaña o ventanas padre.
   - *Prevención:* Los escuchadores de eventos `window.addEventListener("message", ...)` en componentes y hooks (`use-project-github.ts`) deben validar explícitamente que el `event.origin` coincida con el origen esperado de la API antes de procesar el payload.
