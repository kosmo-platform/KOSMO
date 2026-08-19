# `components/ui` — primitivas reutilizables

Estos archivos son bloques genéricos de interfaz (Radix, Tailwind y utilidades de variantes), usados transversalmente por la aplicación.

## Reglas

- Conserva API pública, accesibilidad, `ref` forwarding y variantes existentes; un cambio aquí tiene radio de impacto amplio.
- No introduzcas llamadas API, estado de proyecto ni textos específicos de SDD-PIIF.
- Antes de modificar una primitiva, localiza sus consumidores y prueba los estados visuales afectados.
- Prefiere extender una variante o composición estable antes que duplicar componentes similares.
