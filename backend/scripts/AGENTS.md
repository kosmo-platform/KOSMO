# `backend/scripts` — herramientas operativas

`init_db.py` inicializa el esquema completo de tablas e índices directamente desde los modelos ORM de SQLAlchemy 2.0 (`Base.metadata.create_all()`), desacoplado de Supabase.
`apply_migrations.py` aplica las migraciones SQL legacy de `../migrations` y requiere `DATABASE_URL`.

## Reglas

- Mantén los scripts explícitos, repetibles y seguros ante un entorno incorrecto.
- No imprimas credenciales ni ejecutes una migración contra una base compartida sin autorización.
- Si cambias el orden o protocolo de aplicación, actualiza `backend/README.md` y la guía de migraciones.
