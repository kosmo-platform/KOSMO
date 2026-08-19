# `backend/tests` — pruebas de comportamiento de agentes

Las pruebas actuales cubren propagación de descubrimiento y cascadas entre specs. Son contratos del efecto observable, no solo detalles internos.

## Reglas

- No requieras claves reales, red ni un Supabase real en pruebas unitarias; usa dobles o fixtures controlados.
- Añade casos de ciclo, ausencia de downstream, propuesta rechazada y cambios de esquema cuando modifiques propagación.
- Ejecuta desde `backend` con `pytest`; para una iteración focalizada usa el archivo afectado antes de la suite completa.
