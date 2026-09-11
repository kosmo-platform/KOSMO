# `modules/auth` — identidad y perfil del usuario

`dependencies.py` valida el bearer token JWT mediante Supabase Auth (GoTrue) y construye el objeto `CurrentUser`. `router.py`, `schemas.py` y `service.py` cubren las operaciones de sesión y perfil del usuario.

## Arquitectura de Datos (`models.py` y `repository.py`)

- **`models.py`**: `Profile` modela la tabla `profiles` vinculada a `auth.users(id)` mediante clave foránea con borrado en cascada.
- **`repository.py`**: `ProfileRepository` gestiona la consulta, creación y actualización de perfiles de usuario utilizando SQLAlchemy ORM.

## Reglas

- Protege endpoints privados con `get_current_user`; no aceptes `user_id` del cuerpo como fuente de autoridad.
- El caché de tokens es de proceso y de corta duración: no lo trates como almacenamiento de sesión ni persistencia.
- Mantén las respuestas libres de tokens y datos personales innecesarios.
- Si cambias perfil o onboarding, revisa las tablas/políticas de `backend/migrations/` y los hooks `use-auth`/`use-profile` del frontend.
