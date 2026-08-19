# Migraciones Supabase heredadas del frontend

Estas migraciones son historial SQL de la integración Supabase.

## Reglas

- No reescribas archivos ya aplicados; crea una migración nueva y coordinada con el historial de backend.
- Cualquier tabla de usuario debe tener RLS y políticas alineadas al modelo de propiedad.
- Verifica los consumidores del cliente/frontend y del backend antes de alterar tablas o políticas.
