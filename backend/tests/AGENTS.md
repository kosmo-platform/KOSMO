# `backend/tests` — pruebas de comportamiento y calidad

La suite con `pytest` (**51** archivos `test_*.py`) cubre propagación, Quality Gates, CodegenLock (`lock_mode` y `strict_spec_order`), `static_gates` (`.kosmo/check.py` / `--stage smoke` / entrega no-bloqueante), contenedor persistente, `db_profiles` (`SQLite` default y `PostgreSQL` opt-in), `SqliteSandbox`/`PostgresSandbox`, `project_context`, `citizen_developer_refactor`, `headless_tasks_planner`, `technical_requirements`, `traceability`, regresiones de auditoría (`test_codegen_audit_regressions.py`), invariantes centralizados (`test_backend_centralization_invariants.py`), resiliencia multi-proveedor y huellas selectivas (`test_cross_provider_resilience.py`), OAuth GitHub, chat (`chat` slot y subfases), traducción de proyectos, seguridad de codegen, auth/JWT, rate limiting, migraciones (`test_codegen_sqlite_migrations.py`, `test_codegen_postgres_migrations.py`) y monitoreo/pricing dinámico (`models.dev`, `test_dynamic_pricing.py`). Estado verificado en local: **491 passed / 25 skipped / 15 subtests** (**516** tests recolectados; las 25 omitidas requieren `KOSMO_TEST_DATABASE_URL` o BD descartable configurada).

## Reglas

- No requieras claves reales ni red externa en pruebas unitarias; usa dobles o fixtures controlados (SQLite / mocks).
- Añade casos de ciclo, ausencia de downstream, propuesta rechazada y cambios de esquema cuando modifiques propagación.
- Ejecuta desde `backend` con `pytest`; para una iteración focalizada usa el archivo afectado antes de la suite completa.
- Usa `PYTHONPATH=. pytest tests/ -q` y `ruff check app tests alembic` antes de publicar.
