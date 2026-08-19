# `kosmo/common` — utilidades visuales compartidas

Contiene piezas compartidas de interfaz de producto, incluido el renderizado de Mermaid.

## Reglas

- Mantén estas piezas independientes de una fase o endpoint particular.
- Trata Markdown/diagramas externos como contenido no confiable: usa la ruta de sanitización/render existente y no habilites ejecución de HTML o scripts.
- Un cambio visual aquí debe comprobarse en las vistas que consumen la pieza, especialmente temas, tamaños y estado vacío/error.
