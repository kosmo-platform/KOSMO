# `backend/tests` — pruebas de comportamiento y calidad

La suite con `pytest` cubre propagación, Quality Gates, CodegenLock, OAuth GitHub, chat, seguridad de codegen (sandbox/symlinks/Git), auth/JWT, rate limiting, migraciones y pricing. El estado actual es 221 passed / 13 skipped.

## Reglas

- No requieras claves reales ni red externa en pruebas unitarias; usa dobles o fixtures controlados (SQLite / mocks).
- Añade casos de ciclo, ausencia de downstream, propuesta rechazada y cambios de esquema cuando modifiques propagación.
- Ejecuta desde `backend` con `pytest`; para una iteración focalizada usa el archivo afectado antes de la suite completa.
- Usa `PYTHONPATH=. pytest tests/ -q` y `ruff check app tests alembic` antes de publicar.
