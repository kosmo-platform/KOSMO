# `backend/migrations` — esquema y RLS de Supabase

Las migraciones SQL ordenadas cronológicamente crean perfiles, proyectos, specs, documentos, claves cifradas, configuraciones de agentes, dependencias y registros de uso.

## Reglas no negociables

- Nunca edites una migración que ya pudo haber sido aplicada. Crea otra migración con nombre de fecha/hora y propósito claro.
- Para tablas de datos de usuario, define `owner_id`/`user_id` coherente, habilita RLS y crea políticas de select/insert/update/delete que correspondan al modelo de autorización.
- Revisa en conjunto backend, frontend y cualquier tipo Supabase generado antes de renombrar columnas o contratos.
- La migración debe ser segura ante reejecución cuando el patrón actual lo permita y debe preservar los datos existentes.

## Aplicación

`python scripts/apply_migrations.py` depende de `DATABASE_URL`. No ejecutes SQL contra un entorno compartido sin autorización explícita y sin revisar el plan de rollback.
