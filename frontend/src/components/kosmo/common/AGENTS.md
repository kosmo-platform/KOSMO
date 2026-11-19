# `kosmo/common` — utilidades visuales compartidas

Contiene piezas compartidas de idioma de producto: `LanguageFlag.tsx` y `ProjectLanguageField.tsx` (selector de idioma base `es`/`en` con detección de cambios para traducción). Otras utilidades transversales (`ProjectTree`, toasts, diálogos de confirmación) viven en `../common.tsx`. No existe `MermaidRenderer`.

## Reglas

- Mantén estas piezas independientes de una fase o endpoint particular.
- Un cambio visual aquí debe comprobarse en `NewProjectView`, `ProjectGeneralTab` y `ProjectTranslationModal`, respetando tema claro/oscuro.
