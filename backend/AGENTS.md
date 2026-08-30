# Backend — guía para agentes

## Responsabilidad

`backend/` aloja la API FastAPI de SDD-PIIF. Orquesta autenticación y persistencia Supabase, proyectos, preferencias de agentes, claves cifradas e interacciones LLM. `app/main.py` crea la aplicación y monta los routers bajo el prefijo configurado (actualmente `/api/v1`).

## Estructura

- `app/`: código ejecutable; consulta su guía antes de cambios internos.
- `migrations/`: evolución SQL de Supabase y políticas RLS.
- `tests/`: pruebas de propagación de propuestas.
- `scripts/apply_migrations.py`: aplicador de migraciones que requiere `DATABASE_URL`.
- `framework-*-kit/`: contratos, prompts, rúbricas y esquemas de fases; son documentación/activos de framework, no sustitutos de rutas en ejecución.

El módulo `app/modules/codegen/` orquesta la generación de código con opencode (ver su AGENTS.md:
estrategias de entorno + motor, preflight, pipeline GitHub git-native y retención). Requiere `git` en el servidor.

## Convenciones

- Los routers deben validar entrada con esquemas Pydantic y delegar la lógica a servicios.
- La identidad se obtiene mediante `CurrentUser`/`get_current_user`; para operaciones de datos del usuario, usa un cliente Supabase autenticado para que RLS se evalúe correctamente.
- Centraliza configuración en `app/core/config.py` y errores HTTP en `app/core/errors.py`.
- Trata las API keys como datos secretos: los endpoints devuelven valores enmascarados, no los escribas en logs ni documentación.
- No agregues un router sin registrarlo deliberadamente en `app/main.py` y sin revisar CORS, autenticación y contrato de respuesta.

## Comandos

```powershell
python -m ruff format --check .
python -m ruff check .
pytest
python scripts/apply_migrations.py
```

Usa el último comando solo con una `DATABASE_URL` autorizada y para migraciones ya revisadas; las migraciones no se reescriben después de aplicarse.
