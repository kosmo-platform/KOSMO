# `app/modules` — rebanadas de negocio (Package-by-Feature)

## Estructura

- `auth/`: sesión y perfil del usuario (`Profile`, `ProfileRepository`).
- `projects/`: proyectos, specs, matriz de dependencias N:M, documentos y telemetría de monitoreo (`Project`, `Spec`, `SpecDependency`, `Document`, `ProjectRepository`, `SpecRepository`, `DocumentRepository`).
- `deployments/`: gestión de despliegues 1-Click a Render vía Blueprint (`Deployment`, `DeploymentRepository`).
- `quality_gates/`: control de calidad asistido por LLM: checklists, análisis cruzado y clarificación (`Checklist`, `AnalysisReport`, `ClarifySession`, `QualityGateRepository`).
- `api_keys/`: claves de proveedores cifradas con Fernet y su validación (`ApiKey`, `ApiKeyRepository`).
- `agents/`: orquestación de agentes SDD, chat asistido, configuración de prompts y telemetría (`AgentConfig`, `ChatMessage`, `TokenUsageLog`, `TelemetryRepository`, `ChatRepository`, `AgentConfigRepository`).
- `github/`: conexión OAuth 2.0 y operaciones git nativas con repositorios del usuario.
- `codegen/`: generación de código con opencode (Strategy de entorno + Engine de motor + CodegenLock).

Cada módulo funcional organiza su persistencia y transporte bajo la arquitectura estándar:
`models.py` (ORM) → `repository.py` (queries y datos) → `schemas.py` (Pydantic DTOs) → `service.py` (lógica de dominio) → `router.py` (FastAPI).

## Contratos compartidos

- La autorización y verificación de identidad nace en `auth.dependencies.get_current_user` (vía proveedor de autenticación activo `local` o `supabase`).
- El acceso a datos se realiza exclusivamente con **SQLAlchemy 2.0 ORM** y los repositorios del módulo, asegurando el aislamiento multi-inquilino (`owner_id`/`project_id`) en cada consulta.
- Los routers no deben contener lógica de persistencia directa ni llamadas extensas a LLM o Git; deben delegar en sus servicios.
- No retornes entidades ORM vivas, secretos ni excepciones crudas en las respuestas HTTP; transforma los datos a esquemas Pydantic validados.
- Si un cambio modifica un contrato consumido por React, actualiza simultáneamente el hook/cliente correspondiente en `frontend/src`.
