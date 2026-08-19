# `components/kosmo` — interfaz de producto

Este árbol implementa la experiencia SDD-PIIF: vistas de aplicación, configuración, agentes, workspace, diálogos y utilidades compartidas.

## Subáreas

- `views/`: pantallas de alto nivel.
- `workspace/`: flujo por proyecto/spec, documentos, chat, diseño y generación.
- `agents/`: configuración de roles, prompts y monitoreo.
- `settings/`: claves de proveedor y ajustes globales/de proyecto.
- `modals/`: operaciones modales de GitHub y riesgo del proyecto.
- `common/` y `common.tsx`: piezas compartidas, incluido Mermaid.

## Reglas

- Mantén cada responsabilidad en su área; no conviertas un modal en un estado global si su contexto es local.
- Las acciones destructivas o externas necesitan confirmación, estados pendientes y errores visibles.
- Todos los textos nuevos deben ser traducibles y los datos pasan por hooks/cliente tipado.
