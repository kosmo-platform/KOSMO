# `backend/migrations` — esquema relacional de PostgreSQL

Las migraciones SQL de este directorio son el **bootstrap histórico** para instalaciones Docker. El esquema vigente se versiona después con Alembic; no se editan migraciones ya aplicadas.

- `profiles`: perfiles de la aplicación. El bootstrap los crea vinculados a `auth.users(id)` por compatibilidad, pero la migración `20261111_0001` hace backfill a `public.users` y elimina las FKs de tablas KOSMO hacia `auth.users`.
- `projects`: proyectos con `owner_id`, soft-delete y campos de vinculación de repositorio GitHub.
- `specs`: módulos del sistema ordenados por `position`.
- `spec_dependencies`: tabla de unión normalizada (N:M) con clave compuesta `(spec_id, depends_on_spec_id)` e integridad en cascada.
- `documents`: artefactos de fase; incluye índice único parcial `(project_id, doc_key WHERE spec_id IS NULL)` para evitar duplicados globales.
- `deployments`: tabla normalizada 1:1 con `projects(id)` para el ciclo de vida de despliegues.
- `checklists`, `analysis_reports`, `clarify_sessions`: tablas de control de calidad, incluyendo índice único parcial en `clarify_sessions` para garantizar máximo 1 sesión activa por documento/módulo.
- `api_keys`: almacén de credenciales cifradas por usuario.
- `agent_configs`, `chat_messages`, `token_usage_logs`: persistencia de agentes, historial de chat y telemetría de tokens (`translation` se habilita en la migración Alembic `20261103_2337_f7fde7313475_allow_translation_token_usage.py`).
- `users`: credenciales locales; `20261111_0002` añade `token_version` y la cadena Alembic sigue hasta **`20261120_0001`** (`ensure_provider_models`, precedida por `20261119_2330` `add_model_pricing_rates` y `20261111_2030` `technical_requirements`).

## Reglas no negociables

- Nunca edites una migración ya aplicada. Para cualquier cambio nuevo de esquema crea una revisión Alembic (`alembic revision --autogenerate -m "proposito"` en `backend/alembic/versions/`), no nuevos `.sql` manuales aquí.
- Para tablas de datos de usuario, define `owner_id`/`user_id` coherente, habilita RLS y crea políticas de select/insert/update/delete que correspondan al modelo de autorización.
- Revisa en conjunto backend, frontend y contratos de modelos antes de renombrar columnas o contratos.
- La migración debe ser segura ante reejecución cuando el patrón actual lo permita y debe preservar los datos existentes.

## Aplicación

`python scripts/apply_migrations.py` depende de `DATABASE_URL`. No ejecutes SQL contra un entorno compartido sin autorización explícita y sin revisar el plan de rollback.
