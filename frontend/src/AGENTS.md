# `frontend/src` — aplicación cliente

## Arquitectura

`start.ts`/`server.ts` inicializan TanStack Start. `router.tsx` y `routes/` definen la navegación. La UI de producto vive en `components/kosmo`; los hooks combinan autenticación (Local o Supabase), React Query y `lib/api`; los tipos/constantes compartidos residen en `lib`.

## Flujo principal

El usuario inicia sesión, entra a sus proyectos y usa `Workspace` para navegar fases SDD, editar documentos, conversar con agentes, aceptar propuestas y configurar proveedores. El frontend envía el token de sesión al backend para las rutas protegidas y consume SSE para ejecuciones de agentes.

## Reglas

- No pongas lógica de negocio/persistencia dentro de componentes de vista; extráela a hook/cliente tipado.
- Conserva los query keys e invalidaciones de React Query: son parte de la coherencia entre modales, editores y vistas.
- Nunca derives una propuesta aplicada únicamente de chat o estado local: vuelve a consultar/persistir la fuente de verdad.
- Consulta la guía del subdirectorio más cercano antes de modificarlo.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización de Salidas y Prevención de DOM-XSS:**
   - *Amenaza:* Inyección de scripts y vectores de ejecución mediante contenido Markdown enriquecido generado por LLMs o introducido por usuarios.
   - *Prevención:* Todos los componentes que rendericen HTML (`VibeChat`, `DiffViewerModal`, vistas de documentos) deben filtrar obligatoriamente las cadenas a través de `sanitizeHtml()` y `mdToHtml()` en `lib/markdown.ts`, el cual ejecuta `DOMPurify` bloqueando scripts, iframes no autorizados y atributos de ejecución en línea (`onload`, `onerror`).
2. **Resiliencia ante Respuestas 404 por Control de Acceso (Anti-IDOR):**
   - *Amenaza:* Exposición de información mediante manipulación de URLs en el cliente cuando el backend niega acceso a proyectos ajenos con 404.
   - *Prevención:* Los enrutadores y hooks (`useProject`) interceptan errores 404 redirigiendo de forma segura al usuario a `/` (dashboard) notificando mediante toast que el proyecto no existe o no se encuentra accesible, sin revelar la existencia del recurso a terceros.
3. **Manejo Amigable de Limitación de Tasa (HTTP 429 Too Many Requests):**
   - *Amenaza:* Bloqueo de la interfaz de usuario o bucles de reintento infinitos al exceder las cuotas de 5-10 peticiones por minuto.
   - *Prevención:* El cliente HTTP `apiClient` y los hooks de react-query detectan respuestas 429, capturan el encabezado `Retry-After` y muestran alertas visuales claras indicando los segundos que el usuario debe aguardar antes de reintentar la acción, deshabilitando botones de envío durante ese intervalo.
