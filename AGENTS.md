# Guía para agentes — SDD-PIIF-24-01 (KOSMO)

## Propósito

KOSMO es una plataforma web para la construcción de software guiada por especificaciones (Spec-Driven Development o SDD) orientada a Citizen Developers. La interfaz expone 3 fases de proyecto (**Brief / Descubrimiento**, **Roadmap** y **Specs**) y 3 vistas activas por especificación (**Visión / Overview**, **Requisitos** y **Código**), mientras que el diseño de arquitectura (`design`/`design_files`), las tareas (`tasks`) y el contrato técnico (`technical_requirements`) se generan de forma *headless* detrás de escena para alimentar la generación autónoma de código.

```mermaid
flowchart LR
    FE["Frontend (React + TanStack Router)"] -->|"REST / SSE"| BE["Backend FastAPI"]
    BE -->|"SQLAlchemy 2.0 + Alembic (head 20261120_0001)"| DB["PostgreSQL 16"]
    BE -->|"LangGraph / 1-Turn"| LLM["Proveedores IA (OpenAI, Anthropic, Google, DeepSeek)"]
    BE -->|"ContainerStrategy (DinD / Docker)"| CG["OpenCode Persistente + Sandbox BD (SQLite default / PostgresSandbox) + SandboxVerifier"]
    BE -->|"Git + Device Flow"| GH["GitHub -> Render"]
```

El sistema está arquitectónicamente desacoplado en:
- `backend/`: API REST construida con FastAPI, persistencia relacional con SQLAlchemy 2.0 ORM sobre PostgreSQL, control de versiones de esquema con Alembic, autenticación local nativa (JWT + Bcrypt) y orquestación de agentes IA.
- `frontend/`: Aplicación web moderna basada en React, TanStack Router (enrutamiento por archivos) y Vite con recarga rápida (HMR).
- `docker/`: Configuración y scripts de orquestación de infraestructura para despliegue local y de producción con Docker Compose.

---

## Mapa y Contexto Progresivo

Cada subárbol relevante del proyecto contiene su propio `AGENTS.md` especializado. Las instrucciones del archivo más cercano complementan y rigen su subdirectorio:

```
KOSMO/
├── AGENTS.md                     # [Raíz] Guía macro, arquitectura global y estándares
├── docker-compose.yml            # Stack dev (db, codegen-daemon, backend, frontend, perfiles prod/codegen)
├── prepare.py                    # Asistente de configuración (.env.docker, backend/.env, frontend/.env)
├── .env.example / .env.docker.example # Plantillas de variables de entorno (ENVIRONMENT.md)
├── docker/
│   └── AGENTS.md                 # Topología de contenedores, redes, volúmenes y entrypoints
├── backend/
│   ├── AGENTS.md                 # Arquitectura FastAPI, capas y pruebas
│   ├── alembic.ini / alembic/    # Control de esquema (head actual: 20261120_0001)
│   ├── framework-*-kit/          # Prompts y esquemas de asistentes SDD, diseño y quality gates
│   ├── app/
│   │   ├── core/                 # Config Pydantic, crypto BYOK, limiter, workspace, catálogo de modelos
│   │   ├── db/AGENTS.md          # SQLAlchemy 2.0 ORM (16 modelos), sesiones y Alembic
│   │   └── modules/
│   │       ├── auth/AGENTS.md    # Autenticación local PostgreSQL, JWT HS256 y refresh rotativo
│   │       ├── api_keys/         # Cifrado PBKDF2HMAC y pruebas/sync de claves LLM
│   │       ├── projects/         # Proyectos, specs, dependencias, traducción y documentos
│   │       ├── agents/           # Fases SDD (LangGraph 5 fases / 1-Turn 2 fases), chat y propagación
│   │       ├── quality_gates/    # Clarify, Analyze y Checklist
│   │       ├── codegen/          # OpenCode persistente, static_gates (.kosmo/check.py), db_profiles (SQLite default / Postgres), SandboxVerifier
│   │       ├── deployments/      # Blueprint 1-Click hacia Render
│   │       └── github/           # OAuth Device Flow + clone/commit/push nativos
└── frontend/
    └── AGENTS.md                 # React 19, TanStack Router, Tailwind v4, Query y cliente HTTP/SSE
```

---

## Reglas de Trabajo para Agentes

1. **Consulta contextual:** Lee siempre el `AGENTS.md` del subdirectorio correspondiente antes de modificar o crear código.
2. **Rebanada vertical:** Cualquier nueva funcionalidad de negocio suele involucrar contratos FastAPI (esquemas Pydantic), servicios de dominio, persistencia SQLAlchemy/Alembic y componentes de interfaz en frontend. Mantén la coherencia entre capas.
3. **Esquema y migraciones:** Toda evolución de la base de datos se declara en los modelos SQLAlchemy y se versiona con Alembic (`alembic revision --autogenerate` + `alembic upgrade head`, head `20261120_0001`). En una base de datos vacía, debe ejecutarse antes `docker/postgres/init-auth.sql` y `python scripts/apply_migrations.py` porque Alembic parte alterando tablas del bootstrap SQL (`backend/migrations/`).
4. **Seguridad y Secretos:** Nunca expongas claves privadas, contraseñas, secretos JWT ni variables sensibles en código, documentación o logs. Usa siempre variables de entorno.
5. **No tocar archivos generados:** No edites archivos autogenerados o cachés: `frontend/src/routeTree.gen.ts`, `.tanstack/`, `.vite/`, `__pycache__/`, `node_modules/`, `.venv/` ni `generated_projects/`.

---

## Modos de Ejecución

### Opción 1: Docker Compose (Recomendado)

Inicia el ecosistema completo (PostgreSQL 16, Backend FastAPI con Uvicorn auto-reload y Frontend Vite HMR) con un único comando:

```bash
docker compose --env-file .env.docker up -d --build
```

- Frontend disponible en: `http://localhost:5173`
- Backend API docs (Swagger): `http://localhost:8000/docs`
- PostgreSQL expuesto en: `localhost:5432` (base de datos `kosmo_db`)

Para inspeccionar logs:
```bash
docker compose --env-file .env.docker logs -f backend
```

Para detener los servicios conservando los datos:
```bash
docker compose --env-file .env.docker down
```

### Opción 2: Desarrollo Manual Local (Sin Docker para backend/frontend)

Requiere PostgreSQL 16 en `localhost:5432` y ejecutar antes `python prepare.py`. Si usas `CODEGEN_STRATEGY=container` (default) necesitas Docker activo para Codegen (o configura `CODEGEN_STRATEGY=local` con `opencode` en `PATH`):

```bash
# Terminal 1: Backend (en Windows activar .\.venv\Scripts\Activate.ps1)
cd backend
source .venv/bin/activate
psql "$DATABASE_URL_SYNC" -f ../docker/postgres/init-auth.sql   # solo BD nueva
python scripts/apply_migrations.py
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# Terminal 2: Frontend
cd frontend
bun install
bun run dev
```

---

## Estrategia de Autenticación y Base de Datos

KOSMO opera con una arquitectura autónoma y soberana:

- **Base de datos:** PostgreSQL nativo (local, Docker o servidor dedicado).
- **Autenticación:** Las cuentas se almacenan en `public.users` con contraseñas bcrypt. El access token es un JWT HS256 de 60 minutos; el refresh token rota por versión (`token_version`) y viaja en cookie `HttpOnly`, mientras el access token permanece en el cliente para el flujo SPA. No hay dependencia de Supabase ni de servicios cloud de identidad.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

La plataforma KOSMO opera con un modelo de defensa en profundidad diseñado para garantizar la integridad multi-inquilino sobre PostgreSQL:

1. **Paridad de Seguridad y Prevención de IDOR (Insecure Direct Object Reference):**
   - *Amenaza:* Debido a que las conexiones directas de base de datos vía SQLAlchemy omiten las políticas de Row Level Security (RLS) en conexiones de aplicación, un usuario malicioso podría intentar consultar o modificar proyectos, documentos, artefactos o sesiones de chat ajenas especificando el UUID de otro usuario.
   - *Prevención e Implementación:* El perímetro de seguridad primario reside en la capa de aplicación de FastAPI mediante el guard centralizado `get_authorized_project` y la función `assert_project_owner` en `app.modules.projects.guards`. Todos los endpoints subordinados a un proyecto (documentos, especificaciones, monitoreo, ejecuciones de codegen, Quality Gates, chat y flujos SSE) inyectan esta dependencia de forma obligatoria. Si un usuario intenta acceder a un proyecto que no le pertenece, se retorna un error `HTTP 404 Not Found` para evitar la enumeración de recursos.

2. **Cifrado de Secretos con Aislamiento Criptográfico por Inquilino (BYOK):**
   - *Amenaza:* En un sistema multi-usuario que almacena API keys de proveedores de IA (OpenAI, Anthropic, DeepSeek, GitHub), un compromiso parcial de la base de datos o el uso de una clave simétrica única permite descifrar las claves de todos los inquilinos.
   - *Prevención e Implementación:* En `app.core.crypto`, la derivación de claves simétricas utiliza `PBKDF2HMAC` (SHA-256, 100.000 iteraciones) tomando el `user_id` como sal criptográfica individualizada. El texto cifrado de un inquilino no puede ser descifrado por la clave derivada de otro inquilino. Se mantiene compatibilidad regresiva con la clave maestra para migraciones sin fricción.

3. **Limitación de Tasa (Rate Limiting) por Ventana Deslizante:**
   - *Amenaza:* Ataques de fuerza bruta en inicio de sesión, denegación de servicio (DoS) y consumo indiscriminado de cuotas en endpoints de generación con LLMs y runners de codegen.
   - *Prevención e Implementación:* `app.core.limiter` aplica ventanas deslizantes por usuario autenticado (hash completo del JWT), por cuenta y por IP de confianza. `X-Forwarded-For` solo se acepta desde proxies configurados en `TRUSTED_PROXY_IPS`. Login/Register tienen 60 req/min globales más 10 req/min por cuenta; refresh 30/min; endpoints LLM/codegen 10-15/min; lecturas 60/min. El estado es por proceso: para múltiples workers se requiere un backend compartido (Redis/PostgreSQL).

4. **Saneamiento contra Cross-Site Scripting (XSS) y Sanitización en Frontend:**
   - *Amenaza:* Inyección de etiquetas maliciosas HTML/SVG/JavaScript en mensajes de chat del asistente, notas de revisión o documentos markdown procesados por `dangerouslySetInnerHTML`.
   - *Prevención e Implementación:* Markdown y chat pasan por `mdToHtml()`/DOMPurify; el diff (`DiffViewerModal`) construye su barra de acciones con APIs DOM y no interpola contenido del LLM en HTML. `frontend/serve.mjs` y `frontend/nginx.conf` aplican CSP sin `unsafe-eval`, `X-Frame-Options`, `nosniff` y `Referrer-Policy`. La CSP mantiene `unsafe-inline` para estilos/scripts del build y debe revisarse al cambiar el empaquetado.

5. **Protección en OAuth Device Flow:**
   - *Amenaza:* Exposición del Client Secret en instalaciones descargables o intercambio de códigos/tokens entre usuarios.
   - *Prevención e Implementación:* GitHub usa únicamente el Client ID público compartido. Los endpoints autenticados de `app.modules.github.device_flow` vinculan cada intento al usuario, conservan el `device_code` en el backend, respetan el intervalo/`slow_down` y descartan intentos cancelados o consumidos. El token se guarda cifrado con `ApiKeysService`, sin devolverlo al navegador. No hay callback ni `postMessage`.

6. **Hardening de Infraestructura y Contenedores:**
   - *Amenaza:* Fuga de claves por defecto, escalada desde el runner o acceso al daemon Docker del host.
   - *Prevención e Implementación:* Desarrollo e instalación usan un `codegen-daemon` DinD dedicado con socket Unix compartido solo por backend/init; el runner no recibe socket, corre con `cap_drop=ALL`, `no-new-privileges`, `pids_limit`, `read_only` y una única clave LLM. En DooD `CODEGEN_HOST_WORKSPACE_ROOT` es obligatorio. `app.core.config.validate_production_secrets()` se ejecuta al arrancar y bloquea secretos de desarrollo en producción.

---

## Producto actual: Citizen Developer, Constitución y Codegen

- **Fases visibles vs headless:** Proyectos muestran `Brief`, `Roadmap`, `Specs`; cada Spec muestra `Visión (overview)`, `Requisitos` y `Código`. `design`/`design_files`, `tasks` y `technical_requirements` se generan en segundo plano (headless) para Codegen.
- **Codegen (estrategia contenedor):** `ContainerStrategy` reutiliza 1 contenedor persistente conectado al sandbox de base de datos seleccionado por `CODEGEN_DB_ENGINE` (`sqlite` por defecto mediante `SqliteSandbox` para despliegues multi-proyecto en Render Free, o `postgres` opt-in mediante `PostgresSandbox` dual `kosmo_dev`/`kosmo_verify`), valida en sesión vía `.kosmo/check.py` (`schemas|backend|frontend|smoke|all`) y `kosmo-self-review`, intenta hasta `CODEGEN_MAX_REMEDIATION_ATTEMPTS=2` remediaciones y realiza entrega **no-bloqueante** con advertencias (`warnings`) tras agotar intentos.
- La **Constitución Técnica (steering)** es un documento de solo lectura por proyecto en `Project Settings → Constitution`; no existe una pestaña global. Se usa en Quality Gates y en el contexto de agentes (omitiéndose únicamente en `Clarify` de `brief`/`discovery` para no sesgar preguntas de negocio con detalles de stack).
- Las etiquetas de proyecto se editan en `Project Settings → General` y se guardan en `projects.tags`. El filtro “Todas las etiquetas” del listado está oculto por decisión de producto; no se debe reactivar sin una revisión de UX.
