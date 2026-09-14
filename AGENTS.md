# Guía para agentes — SDD-PIIF-24-01

## Propósito

SDD-PIIF-24-01 es una plataforma web para conducir un flujo de diseño guiado por especificaciones (Spec-Driven Development). El usuario se autentica mediante Supabase Auth, crea proyectos y trabaja las fases de descubrimiento, roadmap, especificaciones, overview, requisitos, diseño y tareas asistido por agentes LLM, culminando en la generación de código. La aplicación está dividida en `backend/` (API FastAPI, persistencia SQLAlchemy 2.0 ORM y agentes) y `frontend/` (interfaz TanStack Start/React).

## Mapa y contexto progresivo

- `backend/`: API FastAPI, persistencia directa en PostgreSQL mediante SQLAlchemy 2.0 ORM y Patrón Repositorio (`app/db/` y `app/modules/*/repository.py`), autenticación JWT con Supabase GoTrue, orquestación de agentes y generación de código.
- `frontend/`: aplicación TanStack Start/React, cliente de autenticación Supabase y experiencia de workspace guiado por fases.
- Cada subárbol relevante contiene su propio `AGENTS.md`. Las instrucciones del archivo más cercano complementan y especializan estas; no las contradigas.

## Reglas de trabajo

1. Lee el `AGENTS.md` más cercano antes de modificar código.
2. Mantén la rebanada vertical: una capacidad de usuario suele requerir contratos FastAPI, persistencia/RLS y estados de UI, no solo una capa.
3. Nunca incluyas secretos, tokens ni valores de `.env` en código, documentación, pruebas o logs. Describe únicamente nombres de variables y usa los ejemplos de entorno.
4. No edites archivos generados o cachés: `frontend/src/routeTree.gen.ts`, `.tanstack/`, `.vite/`, `.codegraph/`, `__pycache__/`, `node_modules/`, `.venv/` ni `generated_projects/`.
5. Conserva la interfaz y los contratos existentes salvo que el cambio requiera una migración explícita y coordinada.

## Desarrollo y validación

### Opción 1: Con Docker Compose (Recomendado)

Desde la raíz del proyecto:
```bash
cp .env.docker.example .env.docker
docker compose up -d --build
```
Esto inicializa PostgreSQL local (`db`), aplica migraciones automáticamente, inicia el backend FastAPI (`backend` en puerto 8000) y levanta el frontend con hot-reload (`frontend` en puerto 5173). Para modo producción con Nginx: `docker compose --profile prod up -d`.

### Opción 2: Desarrollo Manual Local

En terminales separadas:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000

cd frontend
bun run dev
```

Antes de finalizar cambios de backend, ejecuta las pruebas y lint pertinentes desde `backend`; para frontend, ejecuta `bun run lint` y `bun run build` cuando afectes TypeScript/TSX. No afirmes que se ejecutaron validaciones no realizadas.

## Estado del checkout

La aplicación incluye referencias históricas a generación de código. En este checkout, `backend/app/modules/code_agents/` solo contiene caché ignorada y no hay código fuente ni router activo para ese módulo. No reconstruyas ni declares ese flujo como operativo sin recuperar una fuente versionada y verificar su registro en `app/main.py`.
