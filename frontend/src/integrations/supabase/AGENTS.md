# `integrations/supabase` — cliente y autenticación

Este directorio configura los clientes Supabase de navegador/servidor y el acople de sesión que usa el frontend.

## Reglas

- Solo expón variables públicas previstas por Vite; nunca coloques service-role keys u otros secretos de backend en el frontend.
- Conserva la propagación de sesión hacia hooks y el adjuntado de bearer token al cliente API.
- Cambios de auth deben probar inicio, cierre, refresco de sesión y rutas protegidas.
- Mantén `types.ts` sincronizado con el esquema de Supabase cuando cambie el contrato de datos.
