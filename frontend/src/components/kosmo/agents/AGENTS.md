# `kosmo/agents` — configuración y monitoreo de agentes

Esta área edita preferencias de proveedor/modelo/prompt y muestra el monitoreo de proyecto. Usa hooks de API keys, configuración de agentes y monitoreo.

## Reglas

- Mantén separados el alcance global y el override de proyecto; el backend usa claves de slot específicas de proyecto.
- Las listas de proveedores/modelos y sus labels vienen de `useProviderCatalog` (backend); `constants.ts` PROVIDERS es solo fallback de carga.
- **Invariante Estricta de API Keys (Gating)**:
  - Solo los proveedores con una API Key configurada (`hasKey === true`) pueden seleccionarse en los desplegables de agentes.
  - Si un proveedor carece de API Key, se renderiza con el sufijo `(sin API Key)` y la propiedad `disabled`.
  - `ModelSelector` recibe `disabled={!hasKey}`, lo que bloquea completamente el botón disparador, impidiendo abrir el popover o elegir modelos huérfanos.
- **`ModelSelector` (Combobox Moderno con Búsqueda y Scroll Acotado)**:
  - Disparador estilizado que muestra el modelo seleccionado y badge de capacidad (básico, equilibrado, avanzado).
  - Popover flotante con campo de búsqueda reactiva en tiempo real y autofocus.
  - Contenedor con desplazamiento vertical estricto (`max-h-60 overflow-y-auto`) para evitar desbordar modales o contenedores con scroll (`PhaseConfigModal`, `PhaseInspector`).
  - Admite selección de modelos oficiales descubiertos por el backend y también modelos libres o experimentales recién lanzados mediante la opción interactiva `➕ Usar modelo personalizado: "[query]"` o el botón toggle de modo directo (`Personalizado` / `Custom`).
  - Incluye un `<select className="sr-only">` semántico para garantizar accesibilidad de formularios y compatibilidad con renderizado SSR y pruebas unitarias.
  - Todos los textos visibles están internacionalizados con `useTranslation` (soporte completo en español e inglés).
- No muestres ni conserves API keys sin máscara en estado visual persistente.
- Los cambios optimistas deben invalidar o reconciliar la query correspondiente al resultado del backend.
- Las métricas deben reflejar datos que entrega el backend; no presentes valores constantes como consumo real.
