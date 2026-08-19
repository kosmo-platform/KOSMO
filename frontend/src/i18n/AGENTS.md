# `src/i18n` — internacionalización

`index.ts` configura i18next y `locales/es.json`/`locales/en.json` contienen los mensajes de interfaz.

## Reglas

- Toda cadena nueva visible debe tener clave semántica y traducción en ambos idiomas.
- Conserva la estructura de claves entre catálogos; no reutilices una traducción por coincidencia visual si tiene otro significado de dominio.
- Ejecuta la prueba de i18n existente cuando cambies catálogos y verifica interpolaciones/plurales en la UI afectada.
