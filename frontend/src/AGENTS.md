# `frontend/src` — aplicación cliente

## Arquitectura

`start.ts`/`server.ts` inicializan TanStack Start. `router.tsx` y `routes/` definen la navegación. La UI de producto vive en `components/kosmo`; los hooks combinan autenticación local, React Query y `lib/api`; los tipos/constantes compartidos residen en `lib`.

## Flujo principal

El usuario inicia sesión, entra a sus proyectos y usa `Workspace` para navegar fases SDD, editar documentos, conversar con agentes, aceptar propuestas y configurar proveedores. El frontend envía el access token al backend para rutas protegidas; el refresh rota en cookie HttpOnly y las peticiones usan `credentials: "include"`. Consume SSE para agentes y codegen.

## Reglas

- No pongas lógica de negocio/persistencia dentro de componentes de vista; extráela a hook/cliente tipado.
- Conserva los query keys e invalidaciones de React Query: son parte de la coherencia entre modales, editores y vistas.
- Nunca derives una propuesta aplicada únicamente de chat o estado local: vuelve a consultar/persistir la fuente de verdad.
- Consulta la guía del subdirectorio más cercano antes de modificarlo.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Sanitización de Salidas y Prevención de DOM-XSS:**
   - _Amenaza:_ Inyección de scripts y vectores de ejecución mediante contenido Markdown enriquecido generado por LLMs o introducido por usuarios.
   - _Prevención:_ Markdown y chat pasan por `sanitizeHtml()`/`mdToHtml()`. `DiffViewerModal` no interpola datos del LLM en `innerHTML`: la barra de acciones se crea con APIs DOM y `textContent`. No hay bypass de HTML crudo.
2. **Resiliencia ante Respuestas 404 por Control de Acceso (Anti-IDOR):**
   - _Amenaza:_ Exposición de información mediante manipulación de URLs en el cliente cuando el backend niega acceso a proyectos ajenos con 404.
   - _Prevención:_ Los enrutadores y hooks (`useProject`) interceptan errores 404 redirigiendo de forma segura al usuario a `/` (dashboard) notificando mediante toast que el proyecto no existe o no se encuentra accesible, sin revelar la existencia del recurso a terceros.
3. **Manejo Amigable de Limitación de Tasa (HTTP 429 Too Many Requests):**
   - _Amenaza:_ Bloqueo de la interfaz o bucles de reintento al exceder las cuotas de 10-60 peticiones por minuto.
   - _Prevención:_ `apiClient` y React Query detectan 429, respetan `Retry-After` y deshabilitan temporalmente la acción. Los límites actuales van de 10-15 req/min en operaciones LLM/codegen a 60 req/min en lectura; login/registro añaden 10 intentos/min por cuenta.
