# `app/db` — acceso a Supabase

## Responsabilidad

`supabase.py` construye clientes anónimos, administrativos y por usuario. El cliente de usuario recibe el JWT y hace que las consultas PostgREST se sometan a las políticas RLS de la identidad real.

## Reglas

- Para datos de un usuario, prefiere `get_supabase_user_client(access_token)`; no eludas RLS con el cliente administrativo salvo una tarea administrativa explícita y auditada.
- Los clientes globales están cacheados. No los mutas con credenciales de un usuario.
- El archivo contiene una compatibilidad de certificados para desarrollo Windows. No la extiendas como patrón de seguridad de producción ni reduzcas verificación TLS en nuevos clientes.
- Antes de usar una tabla/columna nueva, agrega y aplica una migración con políticas RLS congruentes.
