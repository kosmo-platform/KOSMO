# `src/hooks` — estado remoto y sesión

Los 16 hooks de este directorio (`use-auth`, `use-project`, `use-codegen`, `use-codegen-result`, `use-codegen-settings`, `use-project-lock`, `use-deployment`, `use-project-github`, `use-github-oauth`, `use-api-keys`, `use-agents`, `use-translator-config`, `use-provider-catalog`, `use-monitoring`, `use-local`, `use-profile`) encapsulan React Query, el sistema de autenticación local y el cliente API/SSE.

## Reglas

- Un hook debe exponer datos, carga y error con tipos claros; la vista no debe conocer URLs ni headers.
- Usa query keys estables y anula/invalida las queries afectadas después de mutaciones.
- Obtén el access token desde `useAuth`; no copies tokens a almacenamiento propio ni URLs. El refresh vive en cookie HttpOnly y no debe persistirse en JS.
- Al cambiar un endpoint, ajusta el hook y sus consumidores juntos, incluido el comportamiento optimista y de error.

## Fuentes de verdad backend

- **Proveedores/modelos**: `useProviderCatalog` consume `GET /providers/catalog` (público) y es la
  única fuente de listas/labels de proveedores (`models`, `defaultModel`, `opencodeModels`, `opencodeDefaultModel`, `modelDetails`); `constants.ts` PROVIDERS es solo fallback de carga. Expone `catalogEntryForSlot(catalog, provider, filterOpenCode)` para filtrar dinámicamente el slot `code` a modelos compatibles con OpenCode sin restringir los slots LangChain e `isCatalogModelUnavailable(catalog, provider, model)` para detectar modelos retirados/deprecados en slots persistidos.
- **Política de codegen**: `useCodegenSettings` consume `GET /codegen/settings` (público:
  `retention`, `sync_github`, `level`, `stack`, `strict_spec_order`, `lock_mode`). El front la usa SOLO para UX (banner de GitHub y reglas de bloqueo); la autoridad real es el preflight del backend. No hardcodear la política en componentes.
- **Despliegue**: `useDeployment(projectId, options?)` consume `GET /projects/{id}/deployment`
  (`{deployment, deploy_url, expected_urls}`) y `PUT /projects/{id}/deployment`
  (`openDeploy` → awaiting_blueprint; `confirmUrls` → live). Sin API de Render y SIN polling:
  el estado solo cambia por acción del usuario; los pushes siguientes re-despliegan solos en Render.
  Se configura con `refetchOnWindowFocus: false`, `staleTime: 60_000`, ignora reintentos ante 404/401/403
  y soporta prop `enabled` para no consultar cuando el widget o vista consumidora esté inactiva.
- **Vínculo GitHub por proyecto**: `useProjectGithub` lee/escribe `GET/PUT /projects/{id}/github-config`
  (BD, RLS). No usar localStorage para repo/branch.
- **Generación de código y ciclo de sesión**: `useCodeGen` mantiene un registro global de runs por
  `key`/`runId` (máximo 2 activos por usuario; uno por proyecto). Cada run conserva su propio
  `AbortController`, `lastSeq`, logs y estado de reconexión; el run seleccionado es el que consumen
  los componentes clásicos. Consume `streamCodegenEvents` (SSE) y se reconecta tras reload con
  `attachCodegenStream` (replay por `seq`), sin porcentaje de progreso. El snapshot incluye `userId`
  para aislar runs entre usuarios y se persiste como array en localStorage.
  Al cerrar sesión (`signOut`) o cambiar de cuenta en `useAuth`, se ejecuta `cleanupSession`: purga selectiva de
  `localStorage` (`clearUserSessionStorage` preservando solo `kosmo_lang`, `kosmo_theme`, `kosmo_sidebar_collapsed` y `sb-*`),
  reseteo del registro de runs en memoria (`resetCodeGenState`) y vaciado completo de la caché de TanStack Query (`queryClient.clear()`).
  Reglas del motor de reconexión: NUNCA abortar el stream POST inicial cuando llega `runId`
  (flag `initialStreamOpen`); cierre sin frame terminal → `stream_closed` → consulta `getCodegenRun`
  y backoff limitado a 5 intentos; `run_not_found` (404 HTTP o frame error) → fallback al documento
  durable `documents/code`; 4xx/auth son terminales. El estado `done` lleva `durationMinutes`.
- **Bloqueos, elegibilidad SSOT y resultado durable:** `use-project-lock.ts` sincroniza bloqueos de generación y consume `GET /codegen/projects/{id}/eligibility` como SSOT (`active_frontier`, `can_generate`, `can_regenerate`, `pending_changed_specs`), y `use-codegen-result.ts` lee el resultado persistido en BD (incluyendo `push_failed`, `warnings` y `regeneration_status`/`regeneration_error`, e invalidándose ante el evento `kosmo:refresh-generated`).
- **Configuración de traducción:** `use-translator-config.ts` gestiona proveedor/modelo para `ProjectTranslationModal`.
- **Aplicar propuesta:** no marques la propuesta como aplicada de forma optimista; espera al PUT principal y a los downstream. Si falla el principal, no se aplican downstream.
- **Etiquetas**: el filtro “Todas las etiquetas” está oculto; no reintroduzcas el selector sin decisión de producto. Las etiquetas siguen editándose en Project Settings → General.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento de Sesión y Purga de Caché (`use-auth.tsx`):**
   - _Amenaza:_ Persistencia de tokens o datos sensibles de un usuario anterior en la caché de React Query o en `localStorage` al iniciar sesión con otra cuenta en una máquina compartida.
   - _Prevención:_ La función `cleanupSession` invocada en `signOut` limpia el almacenamiento de sesión de usuario (`kosmo_auth_session`), resetea el registro de runs de `useCodeGen` y ejecuta `queryClient.clear()`, garantizando que ninguna consulta previa quede en memoria.
2. **Autorización GitHub Device Flow (`use-github-oauth.ts`):**
   - El backend vincula el intento al usuario y conserva el `device_code` y token. El hook solo mantiene el identificador opaco/código visible en memoria, hace polling secuencial y respeta el intervalo y rate limiting. Cancela al desmontar o cambiar de usuario; renovar el JWT del mismo usuario no cancela el intento.
3. **Consumo Seguro de API Keys (`use-api-keys.ts`):**
   - _Amenaza:_ Exfiltración innecesaria de credenciales en texto claro.
   - _Prevención:_ Las claves se muestran siempre enmascaradas en la UI (`••••••••`). La invocación al endpoint `/reveal` exige confirmación explícita del usuario y captura errores de rate limiting (10 req/min) evitando peticiones en cascada.
