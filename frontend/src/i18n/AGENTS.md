# `src/i18n` — internacionalización

`index.ts` configura i18next y `locales/es.json`/`locales/en.json` contienen los mensajes de interfaz.

## Reglas

- Toda cadena nueva visible debe tener clave semántica y traducción en ambos idiomas.
- Conserva la estructura de claves entre catálogos; no reutilices una traducción por coincidencia visual si tiene otro significado de dominio.
- Valida interpolaciones, plurales y paridad de claves entre `es.json` y `en.json` junto con `bun test` en `frontend/tests/` (el antiguo `src/i18n/test.js` fue eliminado).
- `modelSelector`: Contiene los textos bilingües para el Combobox de selección de modelos de IA (`searchPlaceholder`, `noModelsFound`, `useCustomModel`, `customMode`, `listMode`, `disabledNoKey`, etc.). Debe mantenerse siempre en paridad exacta entre `es.json` y `en.json`.
