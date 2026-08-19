# `backend/scripts` — herramientas operativas

`apply_migrations.py` aplica las migraciones SQL de `../migrations` y requiere `DATABASE_URL`.

## Reglas

- Mantén los scripts explícitos, repetibles y seguros ante un entorno incorrecto.
- No imprimas credenciales ni ejecutes una migración contra una base compartida sin autorización.
- Si cambias el orden o protocolo de aplicación, actualiza `backend/README.md` y la guía de migraciones.
