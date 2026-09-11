# `backend/migrations` — esquema y RLS de Supabase

Las migraciones SQL ordenadas cronológicamente definen la estructura relacional de la base de datos en PostgreSQL/Supabase:
- `profiles`: perfiles vinculados a `auth.users(id)`.
- `projects`: proyectos con `owner_id`, soft-delete y campos de vinculación de repositorio GitHub.
- `specs`: módulos del sistema ordenados por `position`.
- `spec_dependencies`: tabla de unión normalizada (N:M) con clave compuesta `(spec_id, depends_on_spec_id)` e integridad en cascada.
- `documents`: artefactos de fase; incluye índice único parcial `(project_id, doc_key WHERE spec_id IS NULL)` para evitar duplicados globales.
- `deployments`: tabla normalizada 1:1 con `projects(id)` para el ciclo de vida de despliegues.
- `checklists`, `analysis_reports`, `clarify_sessions`: tablas de control de calidad, incluyendo índice único parcial en `clarify_sessions` para garantizar máximo 1 sesión activa por documento/módulo.
- `api_keys`: almacén de credenciales cifradas por usuario.
- `agent_configs`, `chat_messages`, `token_usage_logs`: persistencia de agentes, historial de chat y telemetría de tokens.

## Reglas no negociables

- Nunca edites una migración que ya pudo haber sido aplicada. Crea otra migración con nombre de fecha/hora y propósito claro.
- Para tablas de datos de usuario, define `owner_id`/`user_id` coherente, habilita RLS y crea políticas de select/insert/update/delete que correspondan al modelo de autorización.
- Revisa en conjunto backend, frontend y cualquier tipo Supabase generado antes de renombrar columnas o contratos.
- La migración debe ser segura ante reejecución cuando el patrón actual lo permita y debe preservar los datos existentes.

## Aplicación

`python scripts/apply_migrations.py` depende de `DATABASE_URL`. No ejecutes SQL contra un entorno compartido sin autorización explícita y sin revisar el plan de rollback.
