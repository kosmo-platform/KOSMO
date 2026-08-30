# `src/hooks` — estado remoto y sesión

Los hooks encapsulan React Query, Supabase y el cliente API para autenticación, proyectos, agentes, claves, perfil y monitoreo.

## Reglas

- Un hook debe exponer datos, carga y error con tipos claros; la vista no debe conocer URLs ni headers.
- Usa query keys estables y anula/invalida las queries afectadas después de mutaciones.
- Obtén el bearer token desde `useAuth`; no copies tokens a almacenamiento propio ni argumentos de URL.
- Al cambiar un endpoint, ajusta el hook y sus consumidores juntos, incluido el comportamiento optimista y de error.

## Fuentes de verdad backend

- **Proveedores/modelos**: `useProviderCatalog` consume `GET /providers/catalog` (público) y es la
  única fuente de listas/labels de proveedores; `constants.ts` PROVIDERS es solo fallback de carga.
- **Vínculo GitHub por proyecto**: `useProjectGithub` lee/escribe `GET/PUT /projects/{id}/github-config`
  (BD, RLS). No usar localStorage para repo/branch.
- **Generación de código**: `useCodeGen` es un singleton global que consume `streamCodeGen` (SSE);
  sin porcentaje de progreso (barra indeterminada). El token de sesión se pasa por `startGeneration`.
