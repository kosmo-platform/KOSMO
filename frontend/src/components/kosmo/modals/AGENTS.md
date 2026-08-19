# `kosmo/modals` — acciones focalizadas

Los modales de este directorio abarcan integración GitHub y zona de peligro de proyecto.

## Reglas

- Mantén el contexto y estado dentro del modal mientras sea posible; no disperses su lógica por la aplicación.
- Las acciones de push, creación remota o borrado requieren confirmación explícita, estado de progreso y mensaje de resultado.
- Cierra o invalida datos solo tras una respuesta exitosa; en error conserva un camino seguro para reintentar.
