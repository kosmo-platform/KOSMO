# `frontend/supabase` — configuración y migraciones locales

Contiene configuración de Supabase y migraciones heredadas/integradas desde el frontend.

## Reglas

- Trata estas migraciones como historial inmutable: crea una nueva para cambios de esquema/políticas, no reescribas una aplicada.
- Coordina cualquier cambio con `backend/migrations/`, clientes Supabase y tipos de frontend para evitar dos fuentes divergentes de verdad.
- Revisa siempre RLS y propiedad de filas; la interfaz no sustituye autorización de base de datos.
