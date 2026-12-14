# `backend/scripts` — herramientas operativas

`init_db.py` inicializa el esquema completo de tablas e índices directamente desde los modelos ORM de SQLAlchemy 2.0 (`Base.metadata.create_all()`) sobre PostgreSQL (solo para desarrollo local desechable; en bases versionadas usar `alembic upgrade head`).

## Reglas

- Mantén los scripts explícitos, repetibles y seguros ante un entorno incorrecto.
- No imprimas credenciales ni ejecutes una migración contra una base compartida sin autorización.
- Si cambias el orden o protocolo de inicialización de BD, actualiza `backend/README.md` y `backend/app/db/AGENTS.md`.
- No uses `init_db.py` como sustituto de Alembic en producción: no crea revisiones en `alembic_version` ni migraciones de datos.
