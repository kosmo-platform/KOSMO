# `modules/auth` — identidad del usuario

`dependencies.py` valida el bearer token con Supabase y entrega `CurrentUser`; `router.py`, `schemas.py` y `service.py` cubren las operaciones de autenticación/perfil.

## Reglas

- Protege endpoints privados con `get_current_user`; no aceptes `user_id` del cuerpo como fuente de autoridad.
- El caché de tokens es de proceso y de corta duración: no lo trates como almacenamiento de sesión ni persistencia.
- Mantén las respuestas libres de tokens y datos personales innecesarios.
- Si cambias perfil o onboarding, revisa las tablas/políticas de `backend/migrations/` y los hooks `use-auth`/`use-profile` del frontend.
