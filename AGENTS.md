# Guía para agentes — SDD-PIIF-24-01 (KOSMO)

## Propósito

KOSMO (SDD-PIIF-24-01) es una plataforma web integral para la construcción de software guiado por especificaciones (Spec-Driven Development o SDD). La plataforma asiste al usuario a lo largo de todas las fases del ciclo de vida del software: descubrimiento de producto, roadmap estratégico, especificaciones formales, visión general (overview), requisitos funcionales, diseño de arquitectura y desglose de tareas, culminando en la generación autónoma de código mediante agentes de Inteligencia Artificial.

El sistema está arquitectónicamente desacoplado en:
- `backend/`: API REST construida con FastAPI, persistencia relacional con SQLAlchemy 2.0 ORM, control de versiones de esquema con Alembic, autenticación agnóstica (Local JWT/Bcrypt o Supabase GoTrue) y orquestación de agentes IA.
- `frontend/`: Aplicación web moderna basada en React, TanStack Router (enrutamiento por archivos) y Vite con recarga rápida (HMR).
- `docker/`: Configuración y scripts de orquestación de infraestructura para despliegue local y de producción con Docker Compose.

---

## Mapa y Contexto Progresivo

Cada subárbol relevante del proyecto contiene su propio `AGENTS.md` especializado. Las instrucciones del archivo más cercano complementan y rigen su subdirectorio:

```
SDD-PIIF-24-01/
├── AGENTS.md                     # [Raíz] Guía macro, arquitectura global y estándares
├── docker-compose.yml            # Orquestador multi-contenedor (db, backend, frontend)
├── .env.docker                   # Variables de entorno activas para Docker (no versionado)
├── .env.docker.example           # Plantilla documentada de variables de entorno
├── docker/
│   └── AGENTS.md                 # Topología de contenedores, redes, volúmenes y entrypoints
├── backend/
│   ├── AGENTS.md                 # Arquitectura de FastAPI, módulos, capas y convenciones
│   ├── alembic.ini               # Configuración de Alembic
│   ├── alembic/                  # Entorno y versiones de migración de base de datos
│   ├── app/
│   │   ├── core/                 # Configuración Pydantic, errores HTTP, catálogo de modelos
│   │   ├── db/
│   │   │   └── AGENTS.md         # Persistencia SQLAlchemy 2.0, sesiones y migraciones Alembic
│   │   └── modules/
│   │       ├── auth/
│   │       │   └── AGENTS.md     # Autenticación Strategy (Local vs Supabase), JWT y usuarios
│   │       ├── projects/         # Proyectos, specs, dependencias y documentos
│   │       ├── agents/           # Configuración de agentes, chat y logs de tokens
│   │       ├── codegen/          # Generación de código autónoma (opencode)
│   │       ├── quality_gates/    # Análisis de calidad, checklists y sesiones de clarificación
│   │       ├── deployments/      # Gestión de despliegues
│   │       └── api_keys/         # Cifrado y gestión de API keys de proveedores LLM
└── frontend/
    └── AGENTS.md                 # Arquitectura de React, TanStack Router, estado y cliente HTTP
```

---

## Reglas de Trabajo para Agentes

1. **Consulta contextual:** Lee siempre el `AGENTS.md` del subdirectorio correspondiente antes de modificar o crear código.
2. **Rebanada vertical:** Cualquier nueva funcionalidad de negocio suele involucrar contratos FastAPI (esquemas Pydantic), servicios de dominio, persistencia SQLAlchemy/Alembic y componentes de interfaz en frontend. Mantén la coherencia entre capas.
3. **Única Fuente de Verdad para Datos:** No utilices scripts SQL manuales. Toda evolución de la base de datos debe originarse en los modelos SQLAlchemy y plasmarse mediante migraciones de Alembic (`alembic revision --autogenerate`).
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

### Opción 2: Desarrollo Manual Local (Sin Docker)

Requiere una instancia de PostgreSQL en ejecución en el puerto 5432:

```powershell
# Terminal 1: Backend
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# Terminal 2: Frontend
cd frontend
bun install
bun run dev
```

---

## Estrategia de Autenticación y Base de Datos (Agnóstica)

KOSMO soporta dos modos de operación mediante variables de entorno en `.env.docker` o `.env`:

1. **Modo Local Autónomo (`AUTH_PROVIDER=local`, `DB_PROVIDER=postgres`):**
   - **Base de datos:** PostgreSQL local o on-premise.
   - **Autenticación:** Las cuentas de usuario se almacenan en la tabla `users` con contraseñas encriptadas en `bcrypt`. Los tokens de sesión son JWTs firmados por FastAPI con `JWT_SECRET_KEY`. Cero dependencias de servicios en la nube.
2. **Modo Supabase (`AUTH_PROVIDER=supabase`, `DB_PROVIDER=supabase`):**
   - **Base de datos:** Instancia remota de PostgreSQL en Supabase conectada vía transaction pooler (puerto 6543) con `statement_cache_size=0`.
   - **Autenticación:** Delegada al servicio Supabase GoTrue mediante `SUPABASE_URL` y `SUPABASE_ANON_KEY`.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

La plataforma KOSMO opera con un modelo de defensa en profundidad diseñado para garantizar la integridad multi-inquilino tanto en despliegues con PostgreSQL local como en Supabase:

1. **Paridad de Seguridad y Prevención de IDOR (Insecure Direct Object Reference):**
   - *Amenaza:* Debido a que las conexiones directas de base de datos vía SQLAlchemy (superusuario o usuario de aplicación) omiten las políticas de Row Level Security (RLS) de PostgreSQL/Supabase, un usuario malicioso podría consultar o modificar proyectos, documentos, artefactos o sesiones de chat ajenas especificando el UUID de otro usuario.
   - *Prevención e Implementación:* El perímetro de seguridad primario reside en la capa de aplicación de FastAPI mediante el guard centralizado `get_authorized_project` y la función `assert_project_owner` en `app.modules.projects.guards`. Todos los endpoints subordinados a un proyecto (documentos, especificaciones, monitoreo, ejecuciones de codegen, Quality Gates, chat y flujos SSE) inyectan esta dependencia de forma obligatoria. Si un usuario intenta acceder a un proyecto que no le pertenece, se retorna un error `HTTP 404 Not Found` para evitar la enumeración de recursos.

2. **Cifrado de Secretos con Aislamiento Criptográfico por Inquilino (BYOK):**
   - *Amenaza:* En un sistema multi-usuario que almacena API keys de proveedores de IA (OpenAI, Anthropic, DeepSeek, GitHub), un compromiso parcial de la base de datos o el uso de una clave simétrica única permite descifrar las claves de todos los inquilinos.
   - *Prevención e Implementación:* En `app.core.crypto`, la derivación de claves simétricas utiliza `PBKDF2HMAC` (SHA-256, 100.000 iteraciones) tomando el `user_id` como sal criptográfica individualizada. El texto cifrado de un inquilino no puede ser descifrado por la clave derivada de otro inquilino. Se mantiene compatibilidad regresiva con la clave maestra para migraciones sin fricción.

3. **Limitación de Tasa (Rate Limiting) por Ventana Deslizante:**
   - *Amenaza:* Ataques de fuerza bruta en inicio de sesión, denegación de servicio (DoS) y consumo indiscriminado de cuotas en endpoints de generación con LLMs y runners de codegen.
   - *Prevención e Implementación:* En `app.core.limiter` se implementa un limitador de ventana deslizante en memoria de cero dependencias con encabezados estándar `Retry-After`, `X-RateLimit-Limit` y `X-RateLimit-Remaining`. Los límites están calibrados por nivel de riesgo:
     - Endpoints pesados y sensibles (Login, Register, Stream de Codegen, Stream de Discovery, Quality Gates Analyze/Clarify, Test/Reveal de API Keys): **5 a 10 ejecuciones por minuto**.
     - Endpoints interactivos de chat y mutaciones de estado: **15 a 30 ejecuciones por minuto**.
     - Endpoints de consulta y navegación CRUD (Lectura de proyectos, documentos, configs): **60 ejecuciones por minuto**.

4. **Saneamiento contra Cross-Site Scripting (XSS) y Sanitización en Frontend:**
   - *Amenaza:* Inyección de etiquetas maliciosas HTML/SVG/JavaScript en mensajes de chat del asistente, notas de revisión o documentos markdown procesados por `dangerouslySetInnerHTML`.
   - *Prevención e Implementación:* En `frontend/src/lib/markdown.ts` y `VibeChat.tsx`, todo el contenido Markdown generado o recibido pasa por `DOMPurify.sanitize()` con listas blancas estrictas de etiquetas y atributos. Se elimina cualquier bypass que retorne HTML crudo no saneado. Además, el servidor web en `frontend/nginx.conf` inyecta encabezados de seguridad: `Content-Security-Policy`, `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff` y `Referrer-Policy: strict-origin-when-cross-origin`.

5. **Protección en OAuth 2.0 y Comunicación Popup:**
   - *Amenaza:* Fuga de tokens JWT en URLs de callback o intercepción de mensajes de ventana `window.opener.postMessage` con comodín `*`.
   - *Prevención e Implementación:* El parámetro `state` de GitHub OAuth en `app.modules.github.service` contiene un nonce criptográfico de un solo uso y el `user_id` cifrados con Fernet, sin incluir jamás el JWT de sesión del usuario. La ventana emergente de callback emite `postMessage` restringido exclusivamente a los orígenes autorizados en `BACKEND_CORS_ORIGINS` y escapa cualquier mensaje de error mediante `html.escape()`.

6. **Hardening de Infraestructura y Contenedores:**
   - *Amenaza:* Fuga de claves por defecto en producción o escalada de privilegios en el host mediante el montaje del socket de Docker.
   - *Prevención e Implementación:* En `docker-compose.yml` se eliminó el montaje de `/var/run/docker.sock` y se removieron fallbacks inseguros en `ENCRYPTION_KEY`. En `app.core.config`, la función `validate_production_secrets` bloquea el arranque en producción si se detectan contraseñas por defecto o claves de menor longitud.
