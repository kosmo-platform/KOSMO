# Estrategia de Persistencia de Roadmap

## Tabla de Documentos (`documents`)

Los artefactos del roadmap se almacenan en la tabla `documents` de la base de datos Supabase con la siguiente firma:

| Columna | Tipo | Valor para Roadmap |
|---|---|---|
| `project_id` | UUID | Identificador del proyecto actual |
| `spec_id` | UUID / NULL | `NULL` (el Roadmap es un artefacto global de proyecto) |
| `doc_key` | String | `"roadmap"` |
| `content` | Text | Contenido Markdown completo del Roadmap |
| `generated` | Boolean | `true` |

## Conflicto y Upsert
Se aplica `upsert` con la restricción `on_conflict="project_id,spec_id,doc_key"`, garantizando que regenerar el roadmap actualice el registro existente.
