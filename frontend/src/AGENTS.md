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
