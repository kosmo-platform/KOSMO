# `src/lib` — contratos y utilidades de cliente

Aquí viven tipos, constantes, cliente API, parsers, almacenamiento local, Markdown, configuración y utilidades sin representación visual.

## Reglas

- La URL base, headers, serialización y tratamiento de errores HTTP se centralizan en `lib/api/`.
- Mantén tipos compartidos congruentes con los esquemas Pydantic y respuestas reales; no uses `any` para ocultar desalineamientos.
- Sanitiza/renderiza Markdown de forma segura y no conviertas contenido de usuario/agente en HTML ejecutable.
- Distingue datos de ejemplo/mock de datos de producción y evita que los mock se filtren en flujos reales.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización Cero-Confianza en Markdown (`markdown.ts`):**
   - _Amenaza:_ Inyección de vectores XSS (como `<img src=x onerror=alert(1)>`, `<svg/onload=...>`, o atributos `javascript:`) procesados a través de bibliotecas de parsing.
   - _Prevención:_ La función `sanitizeHtml()` envuelve toda salida generada por `marked` o por el parser secundario con `DOMPurify.sanitize()`. Solo se admiten etiquetas tipográficas y estructurales esenciales (`ALLOWED_TAGS`), eliminando scripts, objetos y manejadores de eventos.
2. **Cliente HTTP Seguro (`api/client.ts`):**
   - _Amenaza:_ Exposición accidental de tokens JWT en URLs o cabeceras maliciosas.
   - _Prevención:_ `apiClient` inyecta `Authorization: Bearer <token>` exclusivamente en peticiones al origen base del backend. Procesa respuestas `HTTP 429` extrayendo el encabezado `Retry-After` y lanza errores tipados para que la interfaz notifique al usuario sin entrar en bucles de reintentos infinitos.
3. **Cancelación Segura de Lectores de Flujo (`api/api.ts`):**
   - _Amenaza:_ Fuga de memoria y retención indefinida de conexiones HTTP/SSE cuando el usuario navega fuera de la vista o cancela la generación en progreso.
   - _Prevención:_ Los lectores `response.body.getReader()` se limpian de forma determinista mediante `try ... finally { await reader.cancel(); reader.releaseLock(); }`.
