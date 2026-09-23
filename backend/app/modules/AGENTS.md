# `app/modules` — Módulos de Dominio y Negocio (Package-by-Feature)

## Responsabilidad y Propósito

El directorio `app/modules/` organiza todas las funcionalidades de negocio del backend de KOSMO siguiendo la arquitectura **Package-by-Feature**. Cada subdirectorio es una rebanada vertical autónoma que encapsula su modelo relacional, capa de acceso a datos, esquemas de transferencia, lógica de dominio y endpoints HTTP.

---

## Estructura de Subdirectorios

```
app/modules/
├── auth/                 # Gestión de identidad, perfiles de usuario y validación de tokens JWT
├── projects/             # Gestión de proyectos, especificaciones (specs), matriz DAG de dependencias y documentos
├── agents/               # Orquestación de fases SDD (1-Turn), agentes asistidos por LLM, chat y propagación
├── codegen/              # Pipeline de generación autónoma de código mediante opencode, contenedores y runners
├── quality_gates/        # Control de calidad previo al código: checklists, análisis cruzado y clarificación interactiva
├── deployments/          # Automatización de despliegues 1-Click a plataformas Cloud (Render Blueprint)
├── api_keys/             # Almacenamiento seguro cifrado (Fernet) y resolución de claves API de proveedores LLM
└── github/               # Conexión OAuth 2.0 y operaciones git nativas para sincronización de repositorios
```

---

## Descripción Detallada por Módulo

### 1. `agents/` — Orquestación de Fases SDD y LLMs
- **Responsabilidad**: Implementa la ejecución directa de 1 turno (*single-turn*) para las 7 fases del pipeline Spec-Driven Development: Discovery, Roadmap, Specs, Overview, Requirements, Design y Tasks.
- **Flujo**: Pre-carga de contexto en Python desde PostgreSQL, eliminación de tool-calling en generación, persistencia determinista en segundo plano (`_bg_save_document`, `_sync_specs_to_db`) y evaluaciones Fast-Path (0ms).
- **Subpaquete `propagation/`**: Análisis de impacto asistido por LLM y propagación de cambios en cascada downstream a lo largo del DAG de dependencias.

### 2. `projects/` — Núcleo de Proyectos, Especificaciones y Documentos
- **Responsabilidad**: Modela y persiste los artefactos centrales de la aplicación.
- **Entidades Principales**:
  - `Project`: Entidad raíz del proyecto con propiedad por usuario (`owner_id`), repositorio Git vinculado y estado global.
  - `Spec`: Módulo funcional individual con nombre, descripción y orden de ejecución secuencial (`position`).
  - `SpecDependency`: Tabla de asociación relacional N:M que define el Grafo Dirigido Acíclico (DAG) de precedencias (`spec_id` ➔ `depends_on_spec_id`).
  - `Document`: Contenido Markdown de cada fase generado o editado (`brief`, `roadmap`, `overview`, `requirements`, `design_files`, `design`, `tasks`).

### 3. `codegen/` — Motor de Generación Autónoma de Código
- **Responsabilidad**: Transforma las especificaciones de tareas y diseño aprobadas en código fuente real y ejecutable mediante el agente `opencode`.
- **Componentes**:
  - `runner/`: Orquestador del proceso de codegen y recolección de métricas.
  - `strategies/`: Abstracción de entornos de ejecución (ejecución directa en host o contenedor Docker aislado).
  - `lock.py`: Mecanismo de bloqueo `CodegenLock` que impide modificaciones concurrentes en las especificaciones durante la compilación o ejecución del codegen.

### 4. `quality_gates/` — Puertas de Calidad y Validación Cruzada
- **Responsabilidad**: Ejecuta validaciones formales de completitud, consistencia de arquitectura y clarificación antes de proceder a la fase de implementación.
- **Entidades**: `Checklist`, `AnalysisReport`, `ClarifySession`.
- **Servicios**: Generación de listas de comprobación automáticas, matrices de trazabilidad y entrevistas interactivas de clarificación.

### 5. `auth/` — Autenticación y Autorización Desacoplada
- **Responsabilidad**: Proporciona el contexto de usuario autenticado (`CurrentUser`) mediante una interfaz agnóstica de proveedor (`LocalAuthProvider` con JWT/Bcrypt o `SupabaseAuthProvider` con GoTrue).
- **Entidades**: `User` (credenciales locales, rol y estado) y `Profile` (perfil público de usuario).

### 6. `deployments/` — Despliegues Cloud 1-Click
- **Responsabilidad**: Generación automática de especificaciones de infraestructura (*Infrastructure as Code*) y sincronización de despliegues en la nube vía Render Blueprint.
- **Entidades**: `Deployment`.

### 7. `api_keys/` — Bóveda Cifrada de Credenciales LLM
- **Responsabilidad**: Permite a los usuarios registrar sus propias API keys de OpenAI, Anthropic, DeepSeek, Google y Groq.
- **Seguridad**: Todas las claves se almacenan cifradas en reposo utilizando `Fernet` simétrico con la clave maestra del servidor (`ENCRYPTION_KEY`).

### 8. `github/` — Integración con Repositorios Git
- **Responsabilidad**: Flujo de autorización OAuth 2.0 con GitHub, creación de repositorios, clonación, ramas y apertura de Pull Requests con el código generado.

---

## Patrones y Reglas de Arquitectura Compartidas

1. **Estructura Estándar de Capas**: Cada módulo organiza sus archivos siguiendo la jerarquía:
   `models.py` (ORM) ➔ `repository.py` (Consultas y transacciones) ➔ `schemas.py` (DTOs Pydantic) ➔ `service.py` (Lógica de dominio) ➔ `router.py` (Controlador HTTP).
2. **Aislamiento Multi-Inquilino**: Toda operación de lectura o escritura en base de datos DEBE filtrar obligatoriamente por el `owner_id` o `user_id` del usuario autenticado o el `project_id` correspondiente.
3. **Persistencia Exclusiva vía SQLAlchemy 2.0**: No se permite el uso de SQL plano en cadenas no parametrizadas ni scripts DDL directos; todo cambio de esquema se gestiona con revisiones versionadas de Alembic.
4. **Desacoplamiento de Routers**: Los routers de FastAPI solo deben gestionar validación de entrada, llamada al servicio y serialización de salida; nunca deben contener lógica de persistencia directa ni llamadas bloqueantes a LLM.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Paridad Multi-Inquilino y Anti-IDOR Transversal:**
   - *Amenaza:* Acceso ilícito entre usuarios a entidades de cualquier módulo (proyectos, artefactos de calidad, flujos de codegen, llaves API, repositorios).
   - *Prevención:* Ningún router o servicio confía en identificadores pasados por el cliente sin cruzar con `CurrentUser.id`. La propiedad de proyectos se valida centralizadamente con `get_authorized_project` (`HTTP 404` si no coincide).
2. **Cifrado de Credenciales por Inquilino:**
   - *Amenaza:* Compromiso sistémico de credenciales LLM de todos los usuarios ante fallos de aislamiento en base de datos.
   - *Prevención:* `api_keys` y `crypto` utilizan derivación PBKDF2HMAC con sal individual por usuario (`user_id`).
3. **Control de Frecuencia de Ejecución (Rate Limiting):**
   - *Amenaza:* Saturación y DoS en endpoints de inferencia, autenticación o compilación.
   - *Prevención:* Se aplican decoradores `@rate_limit` por ventana deslizante en todos los routers de negocio (10 req/min en endpoints pesados/sensibles, 15-30 req/min en mutaciones de estado y 60 req/min en lectura).
