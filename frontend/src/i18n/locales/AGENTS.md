# Catálogos de traducción

`es.json` y `en.json` son fuentes de mensajes de interfaz.

## Reglas

- Cada clave debe existir con la misma estructura en ambos archivos.
- Mantén placeholders, interpolaciones y pluralización equivalentes.
- No incluyas datos de usuario, tokens ni valores de configuración en los catálogos.
- Los errores de backend (`backendErrors`) y códigos HTTP de fallback (`apiErrors.http401`, `http403`, etc.) deben mantenerse en ambos catálogos con redacción simple y directa, evitando puntos y coma.
