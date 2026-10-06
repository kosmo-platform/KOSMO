# `backend/tests` — pruebas de comportamiento y calidad

La suite de pruebas automatizadas con `pytest` cubre la propagación en cascada, calidad de artefactos (Quality Gates), sesiones de clarificación, reglas de integridad de CodegenLock, OAuth de GitHub y chat de subfases.

## Reglas

- No requieras claves reales ni red externa en pruebas unitarias; usa dobles o fixtures controlados (SQLite / mocks).
- Añade casos de ciclo, ausencia de downstream, propuesta rechazada y cambios de esquema cuando modifiques propagación.
- Ejecuta desde `backend` con `pytest`; para una iteración focalizada usa el archivo afectado antes de la suite completa.
