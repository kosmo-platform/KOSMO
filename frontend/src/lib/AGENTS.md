# `src/lib` — contratos y utilidades de cliente

Aquí viven tipos, constantes, cliente API, parsers, almacenamiento local, Markdown, configuración y utilidades sin representación visual.

## Reglas

- La URL base, headers, serialización y tratamiento de errores HTTP se centralizan en `lib/api/`.
- Mantén tipos compartidos congruentes con los esquemas Pydantic y respuestas reales; no uses `any` para ocultar desalineamientos.
- Sanitiza/renderiza Markdown de forma segura y no conviertas contenido de usuario/agente en HTML ejecutable.
- Distingue datos de ejemplo/mock de datos de producción y evita que los mock se filtren en flujos reales.
