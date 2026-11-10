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
3. **Manejo de Estado con `useAuth`:**  
   Provee `{ user, session, loading, signOut }` basado en la sesión local persistida en `localStorage`.

---

## Modales de Generación y Experiencia Visual Unificada

1. **Fases de Definición de Artefactos (Descubrimiento, Roadmap, Specs, Visión y Requisitos EARS):**
   - Utilizan exclusivamente `AgentWorkingModal` (`src/components/kosmo/workspace/AgentWorkingModal.tsx`).
   - El diálogo presenta un flujo conversacional unificado entre Creador y Revisor en tarjetas de diseño consistentes con la estética de KOSMO.
   - El estado en vivo (`liveStatus`) se integra directamente en la tarjeta activa con indicador animado, sin emplear consolas o terminales negras incrustadas para evitar saltos de interfaz (_layout shifts_).
   - En el paradigma *Citizen Developer*, la UI presenta 3 fases a nivel proyecto (`brief`, `roadmap`, `specs`) y 3 fases a nivel especificación (`overview`, `requirements`, `code`). Las tareas técnicas se generan de forma *headless* en el backend antes de la fase de código.
2. **Fase de Generación de Código (Fase 8 — Código):**
   - Utiliza exclusivamente `CodeGenDetailModal` (`src/components/kosmo/workspace/CodeGenDetailModal.tsx`) y `CodeGenerationWidget`.
   - La terminal negra/consola técnica es de uso exclusivo y reservado para esta fase, donde se ejecutan contenedores Docker reales, comandos CLI (`uv`, `pytest`, `bun`, `git`, `ruff`) y salida de procesos del sistema.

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
   - _Amenaza:_ Inyección de scripts maliciosos a través de respuestas de agentes LLM, descripciones de módulos, o contenido Markdown renderizado mediante `dangerouslySetInnerHTML`.
   - _Prevención:_ Todo contenido HTML generado a partir de Markdown debe procesarse exclusivamente con `mdToHtml()` (`src/lib/markdown.ts`), el cual ejecuta `DOMPurify.sanitize()` con una lista blanca estricta de elementos y atributos permitidos. Queda terminantemente prohibido incorporar bypasses condicionales que devuelvan HTML sin purificar.
2. **Encabezados HTTP de Seguridad en Servidor Web (`nginx.conf`):**
   - _Amenaza:_ Ataques de Clickjacking, MIME-sniffing, cross-origin data leaks o inyección de recursos no autorizados en producción.
   - _Prevención:_ La configuración de Nginx en `frontend/nginx.conf` aplica en todas las respuestas los encabezados:
     - `Content-Security-Policy`: Restringe scripts y estilos a dominios de confianza y orígenes locales.
     - `X-Frame-Options: SAMEORIGIN`: Previene la incrustación del dashboard en iframes externos.
     - `X-Content-Type-Options: nosniff`: Impide que el navegador adivine tipos MIME fuera de los declarados.
     - `Referrer-Policy: strict-origin-when-cross-origin`: Protege la privacidad de las rutas en enlaces externos.
3. **Manejo Seguro de Sesiones y Almacenamiento:**
   - _Amenaza:_ Exfiltración de tokens JWT mediante código de terceros o plugins del navegador.
   - _Prevención:_ `apiClient` maneja los tokens en memoria y en almacenamiento local de forma estrictamente acotada a la API de KOSMO. Los tokens nunca se imprimen en consola ni se incluyen en parámetros de búsqueda en la barra de direcciones URL.
4. **Autorización GitHub Device Flow:**
   - La conexión usa el código visible y un botón que abre GitHub en una ventana emergente, con polling autenticado en `useGithubOAuth`. La ventana no conserva `opener` y se cierra al finalizar el intento. El backend valida la URL de verificación y mantiene las credenciales; el frontend no recibe tokens GitHub ni usa `postMessage`. Cancela intentos al cambiar usuario/desmontar y respeta intervalos de polling.
