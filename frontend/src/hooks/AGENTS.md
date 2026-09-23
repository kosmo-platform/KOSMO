# `src/hooks` — estado remoto y sesión

Los hooks encapsulan React Query, el proveedor de autenticación activo (`local` o `supabase`) y el cliente API para proyectos, agentes, claves, perfil y monitoreo.

## Reglas

- Un hook debe exponer datos, carga y error con tipos claros; la vista no debe conocer URLs ni headers.
- Usa query keys estables y anula/invalida las queries afectadas después de mutaciones.
- Obtén el bearer token desde `useAuth`; no copies tokens a almacenamiento propio ni argumentos de URL.
- Al cambiar un endpoint, ajusta el hook y sus consumidores juntos, incluido el comportamiento optimista y de error.

## Fuentes de verdad backend

- **Proveedores/modelos**: `useProviderCatalog` consume `GET /providers/catalog` (público) y es la
  única fuente de listas/labels de proveedores; `constants.ts` PROVIDERS es solo fallback de carga.
- **Política de codegen**: `useCodegenSettings` consume `GET /codegen/settings` (público:
  retention/sync_github/level/stack). El front la usa SOLO para UX (banner de GitHub,
  texto informativo); la autoridad real es el preflight del backend. No hardcodear la política en componentes.
- **Despliegue**: `useDeployment(projectId, options?)` consume `GET /projects/{id}/deployment`
  (`{deployment, deploy_url, expected_urls}`) y `PUT /projects/{id}/deployment`
  (`openDeploy` → awaiting_blueprint; `confirmUrls` → live). Sin API de Render y SIN polling:
  el estado solo cambia por acción del usuario; los pushes siguientes re-despliegan solos en Render.
  Se configura con `refetchOnWindowFocus: false`, `staleTime: 60_000`, ignora reintentos ante 404/401/403
  y soporta prop `enabled` para no consultar cuando el widget o vista consumidora esté inactiva.
- **Vínculo GitHub por proyecto**: `useProjectGithub` lee/escribe `GET/PUT /projects/{id}/github-config`
  (BD, RLS). No usar localStorage para repo/branch.
- **Generación de código y ciclo de sesión**: `useCodeGen` es un singleton global que consume `streamCodegenEvents` (SSE)
  y se re-conecta tras reload con `attachCodegenStream` (replay por `seq` desde un snapshot en localStorage);
  sin porcentaje de progreso (barra indeterminada). El snapshot incluye `userId` para aislar runs entre usuarios.
  El token de sesión se pasa por `startGeneration`.
  Al cerrar sesión (`signOut`) o cambiar de cuenta en `useAuth`, se ejecuta `cleanupSession`: purga selectiva de
  `localStorage` (`clearUserSessionStorage` preservando solo `kosmo_lang` y `kosmo_sidebar_collapsed`),
  reseteo del singleton en memoria (`resetCodeGenState`) y vaciado completo de la caché de TanStack Query
  (`queryClient.clear()`).
  Reglas del motor de reconexión: NUNCA abortar el stream POST inicial cuando llega `runId`
  (flag `initialStreamOpen`); cierre sin frame terminal → `stream_closed` → consulta `getCodegenRun`
  y backoff; `run_not_found` (404 HTTP o frame error) → fallback al documento durable
  `documents/code`; el estado `done` lleva `durationMinutes` (calculado por el backend) que el
  widget y el modal renderizan al final.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento de Sesión y Purga de Caché (`use-auth.tsx`):**
   - *Amenaza:* Persistencia de tokens o datos sensibles de un usuario anterior en la caché de React Query o en `localStorage` al iniciar sesión con otra cuenta en una máquina compartida.
   - *Prevención:* La función `cleanupSession` invocada en `signOut` limpia el almacenamiento de sesión de usuario (`kosmo_auth_session`), resetea el estado singleton de `useCodeGen` y ejecuta `queryClient.clear()`, garantizando que ninguna consulta previa quede en memoria.
2. **Validación de Origen en Flujos OAuth (`use-project-github.ts`):**
   - *Amenaza:* Recepción de eventos maliciosos o falsificados mediante `window.addEventListener("message")`.
   - *Prevención:* El escuchador de mensajes emergentes comprueba estrictamente que `event.origin` pertenezca al dominio configurado del backend antes de procesar el evento `KOSMO_GITHUB_OAUTH_SUCCESS`.
3. **Consumo Seguro de API Keys (`use-api-keys.ts`):**
   - *Amenaza:* Exfiltración innecesaria de credenciales en texto claro.
   - *Prevención:* Las claves se muestran siempre enmascaradas en la UI (`••••••••`). La invocación al endpoint `/reveal` exige confirmación explícita del usuario y captura errores de rate limiting (10 req/min) evitando peticiones en cascada.
