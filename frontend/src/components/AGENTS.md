# `src/components` — componentes de interfaz

`kosmo/` contiene la interfaz específica de KOSMO. `ui/` contiene únicamente `sonner.tsx` (wrapper de `Toaster` sobre `sonner`, sin primitivas Radix/shadcn). Consulta la guía más cercana antes de editar.

## Reglas

- Mantén componentes pequeños, tipados y accesibles; los botones, diálogos y formularios deben tener etiquetas, `id` y estados de interacción claros.
- Reutiliza patrones compartidos de `kosmo/common.tsx` y `kosmo/common/` en vez de duplicar lógica transversal.
- No ocultes errores de red de forma silenciosa: deja que el hook entregue una experiencia clara y recuperable.
- Evita acoplar una primitiva genérica a una API o fase SDD concreta.
