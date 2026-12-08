# `kosmo/agents` — configuración y monitoreo de agentes

Esta área configura proveedor y modelo para fases, traductor y slot `chat`, además de mostrar monitoreo global/de proyecto (sin edición de prompts desde UI). Usa hooks de API keys, configuración de agentes, traductor y monitoreo.

## Archivos y Componentes Reales

- **Flujo y Configuración:** `FlowCanvas.tsx` (grafo de 6 tarjetas activas: `discovery`, `roadmap`, `specs`, `overview`, `requirements`, `code` — el flujo Citizen Developer oculta `design`/`tasks`), `PhaseNodeCard.tsx`, `PhaseConfigModal.tsx`, `CodingAgentsTab.tsx`, `ChatConfigCard.tsx` (`ChatAgentCard`, slot `chat`), `AgentConfigCard.tsx`, `AgentPicker.tsx`, `AgentRow.tsx`, `AgentArchitectureModal.tsx`, `TranslatorConfigCard.tsx`, `ProviderIcons.tsx` (consume `src/icons/*`).
- **Selector y Monitoreo:** `ModelSelector.tsx`, `ProviderPricingCatalog.tsx` (tabla filtrable de modelos y tarifas USD/1M), `GlobalMonitoringTab.tsx`, `ProjectMonitoringTab.tsx`, `PricingNotice.tsx` (enlaces oficiales de precios por proveedor, fecha `verified_at` y botón desplegable de tarifas por modelo).

## Reglas

- Mantén separados el alcance global y el override de proyecto; el backend usa claves de slot específicas de proyecto.
- **Origen 100% Dinámico y Cero Modelos Quemados**:
  - Las listas de modelos no están quemadas en constantes del cliente (`models: []` inicial).
  - Provienen exclusivamente de `useProviderCatalog`, el cual consulta el catálogo dinámico servido por el backend tras comunicarse con las APIs oficiales de cada proveedor.
  - Para el slot de generación de código (`code`), `AgentConfigCard.tsx` recibe `filterOpenCode` (desde `PhaseConfigModal`) y usa `catalogEntryForSlot(catalog, provider, filterOpenCode)` para ofrecer únicamente los modelos compatibles con OpenCode (`opencode_models` / `opencode_default_model` verificados contra `models.dev`), mostrando un aviso ámbar (`agentCard.opencodeUnsupportedNotice`) si había seleccionado un modelo incompatible, o un aviso ámbar informativo (`agentCard.codeLimitedNotice` / `agentCard.codeLimitedNoticeWithRecommendation`) cuando `modelDetails[model].code_limited === true` indica que ese modelo suele pausar o rechazar specs grandes (sin bloquear su uso manual), sin restringir el catálogo completo (`models`) en los slots de documentos, `translator` y `chat`. Además, `AgentConfigCard.tsx`, `AgentPicker.tsx`, `AgentRow.tsx` y `FlowCanvas.tsx` (estado `"partial"`) consumen `isCatalogModelUnavailable` para mostrar un aviso ámbar (`agentCard.deprecatedModelNotice`) cuando un slot conserva un modelo ya retirado/inactivo en el catálogo vivo del proveedor para que el usuario lo sustituya manualmente.
- **Invariante Estricta de API Keys (Gating)**:
  - Solo los proveedores con una API Key configurada (`hasKey === true`) pueden seleccionarse en los desplegables de agentes.
  - Si un proveedor carece de API Key, se renderiza con el sufijo `(sin API Key)` y la propiedad `disabled`.
  - `ModelSelector` recibe `disabled={!hasKey}`, lo que bloquea completamente el botón disparador, impidiendo abrir el popover o elegir modelos huérfanos.
- **`ModelSelector` (Combobox con Búsqueda y Scroll Acotado)**:
  - Disparador estilizado que muestra el modelo seleccionado (con resolución insensible a mayúsculas/prefijos/alias), badge de razonamiento cuando `is_reasoning=true`, `(alias)` si aplica y, cuando `model_details` incluye tarifas desde `GET /api/v1/providers/catalog`, muestra el costo compacto por millón de tokens (`in / out · 1M`) en el botón disparador y en cada opción, más el detalle completo (tarifas entrada/salida, descuento de caché y umbral/tarifas de contexto largo) debajo del selector.
  - Popover flotante con campo de búsqueda reactiva en tiempo real y autofocus.
  - Contenedor con desplazamiento vertical (`max-h-52 overflow-y-auto`) para evitar desbordar modales (`PhaseConfigModal`, `TranslatorConfigCard`, `ChatConfigCard`).
  - Filtra exclusivamente modelos descubiertos por el backend (`entry?.models`, preservando un valor heredado no listado si ya estaba guardado; sin modo `Personalizado`/`Custom` libre).
  - Incluye un `<select className="sr-only">` semántico para garantizar accesibilidad de formularios y compatibilidad con renderizado SSR y pruebas unitarias.
  - `ProviderPricingCatalog.tsx` renderiza únicamente una tabla limpia con buscador (Entrada/1M, Salida/1M, Caché/1M, badge de razonamiento y contexto largo), mostrada bajo demanda al pulsar *"Ver modelos y precios"* en `ProviderKeyCard` o *"Ver valores por modelo"* en `PricingNotice.tsx`.
  - Las advertencias de estimación y enlaces oficiales de tarifas viven en `PricingNotice.tsx` (alimentado por `verified_at` y `source_url` dentro de `modelDetails`).
  - Todos los textos visibles están internacionalizados con `useTranslation` (soporte completo en español e inglés).
- **Invalidación Reactiva de Caché**:
  - Al cargar las llaves iniciales del usuario, guardar o verificar una clave en `useApiKeys` (`saveKey`, `testKey`), se invalida la query `provider_catalog` (y se revalida tras unos segundos en arranque en frío), actualizando modelos y precios sin recargar la página.
- No muestres ni conserves API keys sin máscara en estado visual persistente.
- Los cambios optimistas deben invalidar o reconciliar la query correspondiente al resultado del backend.
- Las métricas deben reflejar datos que entrega el backend; no presentes valores constantes como consumo real.
