# `src/components` — componentes de interfaz

`kosmo/` contiene la interfaz específica de SDD-PIIF. `ui/` ofrece primitivas reutilizables basadas en Radix/Tailwind. Consulta la guía más cercana antes de editar.

## Reglas

- Mantén componentes pequeños, tipados y accesibles; los botones, diálogos y formularios deben tener etiquetas y estados de interacción claros.
- Importa primitivas de `ui/` y patrones de `kosmo/common` en vez de crear estilos equivalentes repetidos.
- No ocultes errores de red de forma silenciosa: deja que el hook entregue una experiencia clara y recuperable.
- Evita acoplar una primitiva genérica a una API o fase SDD concreta.
