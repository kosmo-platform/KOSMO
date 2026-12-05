# `kosmo/common` — utilidades visuales compartidas

Contiene piezas compartidas de idioma de producto y metadatos: `LanguageFlag.tsx`, `ProjectLanguageField.tsx` (selector de idioma base `es`/`en` con detección de cambios para traducción) y `ProjectDescriptionEditor.tsx` (editor Markdown/TipTap con toggle raw y límite de 2000 caracteres usado en `NewProjectView` y `ProjectGeneralTab`). Otras utilidades transversales (`ProjectTree`, `isSpecOrderUnlocked`, `isSpecPhaseUnlockedFor`, toasts, diálogos de confirmación) viven en `../common.tsx`. No existe `MermaidRenderer`.

## Reglas

- Mantén estas piezas independientes de una fase o endpoint particular.
- Un cambio visual aquí debe comprobarse en `NewProjectView`, `ProjectGeneralTab` y `ProjectTranslationModal`, respetando tema claro/oscuro.
