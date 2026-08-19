# Guía para agentes — SDD-PIIF-24-01

## Propósito

SDD-PIIF-24-01 es una plataforma web para conducir un flujo de diseño guiado por especificaciones. El usuario se autentica con Supabase, crea proyectos y trabaja las fases de descubrimiento, roadmap, especificaciones, overview, requisitos, diseño y tareas mediante agentes LLM. La aplicación está dividida en `backend/` (API y lógica) y `frontend/` (interfaz TanStack Start/React).

## Mapa y contexto progresivo

- `backend/`: FastAPI, Supabase, autenticación, persistencia, endpoints y agentes.
- `frontend/`: aplicación TanStack Start/React, Supabase de cliente y la experiencia del workspace.
- Cada subárbol relevante contiene su propio `AGENTS.md`. Las instrucciones del archivo más cercano complementan y especializan estas; no las contradigas.

## Reglas de trabajo

1. Lee el `AGENTS.md` más cercano antes de modificar código.
2. Mantén la rebanada vertical: una capacidad de usuario suele requerir contratos FastAPI, persistencia/RLS y estados de UI, no solo una capa.
3. Nunca incluyas secretos, tokens ni valores de `.env` en código, documentación, pruebas o logs. Describe únicamente nombres de variables y usa los ejemplos de entorno.
4. No edites archivos generados o cachés: `frontend/src/routeTree.gen.ts`, `.tanstack/`, `.vite/`, `.codegraph/`, `__pycache__/`, `node_modules/`, `.venv/` ni `generated_projects/`.
5. Conserva la interfaz y los contratos existentes salvo que el cambio requiera una migración explícita y coordinada.

## Desarrollo y validación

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
