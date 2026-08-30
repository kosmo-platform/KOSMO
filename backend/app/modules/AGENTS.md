# `app/modules` — rebanadas de negocio

## Estructura

- `auth/`: sesión y perfil del usuario.
- `projects/`: proyectos, specs, documentos y monitoreo.
- `api_keys/`: claves de proveedores cifradas y su validación.
- `agents/`: generación, chat, configuración y propagación de fases SDD.
- `github/`: conexión y operaciones con repositorios del usuario.
- `codegen/`: generación de código con opencode (Strategy de entorno + Engine de motor).

Cada módulo usa el patrón `router.py` → `schemas.py` → `service.py`. Las rutas no deben contener lógica de persistencia ni llamadas LLM/GitHub extensas.

## Contratos compartidos

- La autorización nace en `auth.dependencies.get_current_user`.
- Conserva el JWT al cruzar router y servicio cuando se consulte Supabase; eso preserva RLS.
- No retornes secretos, excepciones crudas ni objetos de proveedores directamente.
- Si un cambio modifica un contrato consumido por React, actualiza simultáneamente el hook/cliente correspondiente en `frontend/src`.
