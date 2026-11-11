# `backend/scripts` — herramientas operativas

`init_db.py` inicializa el esquema completo de tablas e índices directamente desde los modelos ORM de SQLAlchemy 2.0 (`Base.metadata.create_all()`) sobre PostgreSQL.
`apply_migrations.py` aplica el bootstrap SQL de `../migrations` (idempotente mediante `private.app_migrations`) y requiere `DATABASE_URL`/`DATABASE_URL_SYNC`. Es el paso previo a `alembic upgrade head` en el entrypoint de Docker.

## Reglas

- Mantén los scripts explícitos, repetibles y seguros ante un entorno incorrecto.
- No imprimas credenciales ni ejecutes una migración contra una base compartida sin autorización.
- Si cambias el orden o protocolo de aplicación, actualiza `backend/README.md` y `backend/migrations/AGENTS.md`.
- No uses `init_db.py` como sustituto de Alembic en producción: no crea triggers ni migraciones de datos.
