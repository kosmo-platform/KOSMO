# `src/hooks` — estado remoto y sesión

Los hooks encapsulan React Query, Supabase y el cliente API para autenticación, proyectos, agentes, claves, perfil y monitoreo.

## Reglas

- Un hook debe exponer datos, carga y error con tipos claros; la vista no debe conocer URLs ni headers.
- Usa query keys estables y anula/invalida las queries afectadas después de mutaciones.
- Obtén el bearer token desde `useAuth`; no copies tokens a almacenamiento propio ni argumentos de URL.
- Al cambiar un endpoint, ajusta el hook y sus consumidores juntos, incluido el comportamiento optimista y de error.
