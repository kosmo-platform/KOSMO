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

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Protección en Modales y Diálogos de Ajustes (`settings/`, `modals/`):**
   - *Amenaza:* Revelación accidental o no autorizada de claves secretas de API keys de LLM o credenciales Git.
   - *Prevención:* Las interfaces de `Settings` muestran las claves permanentemente enmascaradas con puntos (`••••`). La visualización en texto plano (`/reveal`) exige confirmación manual explícita con advertencia al usuario y captura defensiva de cuotas de rate limiting (10 req/min).
2. **Sanitización de Visualizaciones y Diagramas:**
   - *Amenaza:* Inyección de código script malicioso a través de etiquetas de nodos en diagramas Mermaid o descripciones de componentes.
   - *Prevención:* Los textos y etiquetas inyectados en renderizadores Mermaid o componentes comunes son saneados previamente para prevenir vectores de inyección en el árbol SVG.
