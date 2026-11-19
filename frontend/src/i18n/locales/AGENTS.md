# Catálogos de traducción

`es.json` y `en.json` son fuentes de mensajes de interfaz.

## Reglas

- Cada clave debe existir con la misma estructura en ambos archivos.
- Mantén placeholders, interpolaciones y pluralización equivalentes.
- No incluyas datos de usuario, tokens ni valores de configuración en los catálogos.
- Los errores de backend (`backendErrors`), códigos HTTP (`apiErrors.*`), traducción de proyectos, estructura documental y estados multi-run/push de codegen (`push_failed`, advertencias) deben mantenerse con paridad exacta entre ambos idiomas y redacción directa.
