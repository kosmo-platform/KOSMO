# `integrations/supabase` — cliente y autenticación (Opcional)

Este directorio configura los clientes Supabase de navegador/servidor para despliegues en la nube. Cuando el sistema corre en modo local (`VITE_AUTH_PROVIDER=local`), este módulo se desacopla mediante un cliente proxy seguro y todas las operaciones de autenticación se resuelven de forma autónoma con el backend FastAPI y `localStorage`.

## Reglas

- Solo expón variables públicas previstas por Vite; nunca coloques service-role keys u otros secretos de backend en el frontend.
- En modo local (`VITE_AUTH_PROVIDER=local`), el middleware y los hooks no deben invocar endpoints remotos de Supabase ni realizar polling a la nube.
- Conserva la propagación de sesión hacia hooks y el adjuntado de bearer token al cliente API.
- Cambios de auth deben probar inicio, cierre, refresco de sesión y rutas protegidas tanto en modo local como con Supabase.
- Mantén `types.ts` sincronizado con el esquema de datos cuando cambie el contrato.
