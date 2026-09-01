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
- **Política de codegen**: `useCodegenSettings` consume `GET /codegen/settings` (público:
  retention/sync_github/level/stack/auto_deploy). El front la usa SOLO para UX (banner de GitHub,
  texto informativo); la autoridad real es el preflight del backend. No hardcodear la política en componentes.
- **Despliegue**: `useDeployment(projectId)` consume `GET /projects/{id}/deployment` y
  `POST /projects/{id}/deploy` con poll (refetchInterval 10 s) solo mientras el estado sea
  `created/deploying`; se detiene en estados terminales. Nunca hagas polling infinito.
- **Vínculo GitHub por proyecto**: `useProjectGithub` lee/escribe `GET/PUT /projects/{id}/github-config`
  (BD, RLS). No usar localStorage para repo/branch.
- **Generación de código**: `useCodeGen` es un singleton global que consume `streamCodegenEvents` (SSE)
  y se re-conecta tras reload con `attachCodegenStream` (replay por `seq` desde un snapshot en localStorage);
  sin porcentaje de progreso (barra indeterminada). El token de sesión se pasa por `startGeneration`.
  Reglas del motor de reconexión: NUNCA abortar el stream POST inicial cuando llega `runId`
  (flag `initialStreamOpen`); cierre sin frame terminal → `stream_closed` → consulta `getCodegenRun`
  y backoff; `run_not_found` (404 HTTP o frame error) → fallback al documento durable
  `documents/code`; el estado `done` lleva `durationMinutes` (calculado por el backend) que el
  widget y el modal renderizan al final.
