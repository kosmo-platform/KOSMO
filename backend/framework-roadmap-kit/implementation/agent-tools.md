# Herramientas del Agente de Roadmap

## Herramientas de Lectura
- `read_full_brief()`: Lee el documento de descubrimiento del producto completo guardado en Supabase/BD.

## Herramientas de Escritura / Persistencia
- `save_roadmap(content: str)`: Guarda el documento Markdown del Roadmap en la base de datos bajo el `doc_key="roadmap"` con `spec_id=null`. Valida y emite notificaciones.

## Herramientas de Inspección y Verificación
- `read_full_roadmap()`: Utilizada por el middleware de rúbrica para verificar que el contenido guardado sea válido y cumpla con todos los criterios de arquitectura.
