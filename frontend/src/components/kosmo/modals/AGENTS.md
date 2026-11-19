# `kosmo/modals` — acciones focalizadas

Los modales de este directorio abarcan integración GitHub (`GitPanelModal.tsx`), zona de peligro de proyecto (`ProjectDangerZone.tsx`) y traducción de proyecto (`ProjectTranslationModal.tsx`, `TranslationDialogView.tsx`).

```mermaid
sequenceDiagram
    participant PG as "ProjectGeneralTab"
    participant PM as "ProjectTranslationModal"
    participant TV as "TranslationDialogView"
    participant API as "streamTranslation (SSE)"
    PG->>PM: "Evento kosmo:translate-project (o props)"
    PM->>TV: "Muestra vista previa y progreso por documento"
    TV->>API: "POST /projects/{id}/translation/stream"
```

## Reglas

- Mantén el contexto y estado dentro del modal mientras sea posible; no disperses su lógica por la aplicación.
- Las acciones de push, creación remota o borrado requieren confirmación explícita, estado de progreso y mensaje de resultado.
- Cierra o invalida datos solo tras una respuesta exitosa; en error conserva un camino seguro para reintentar.
- `GitPanelModal`: cuando GitHub no está conectado, usa `useGithubOAuth` y `GitHubDevicePrompt` (Device Flow con código, enlace, cancelación e invalidaciones de React Query). No dupliques lógica de conexión, no uses `postMessage` ni pidas tokens manuales.

- `GitPanelModal` elimina las claves `kosmo.phase.*` afectadas después de un Pull exitoso para que los editores no muestren contenido local obsoleto.
- `ProjectTranslationModal` escucha `kosmo:translate-project` o props directos y delega en `TranslationDialogView` el streaming SSE, cancelación e invalidación de queries de proyecto/documentos al completar.
