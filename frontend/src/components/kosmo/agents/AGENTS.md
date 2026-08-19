# `kosmo/agents` — configuración y monitoreo de agentes

Esta área edita preferencias de proveedor/modelo/prompt y muestra el monitoreo de proyecto. Usa hooks de API keys, configuración de agentes y monitoreo.

## Reglas

- Mantén separados el alcance global y el override de proyecto; el backend usa claves de slot específicas de proyecto.
- No muestres ni conserves API keys sin máscara en estado visual persistente.
- Los cambios optimistas deben invalidar o reconciliar la query correspondiente al resultado del backend.
- Las métricas deben reflejar datos que entrega el backend; no presentes valores constantes como consumo real.
