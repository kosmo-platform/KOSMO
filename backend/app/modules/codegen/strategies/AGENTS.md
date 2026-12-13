# Subsistema de Estrategias de Generación de Código (`codegen/strategies/`)

## Propósito y Arquitectura
Este paquete implementa el patrón de diseño **Strategy** para desacoplar **el motor de generación** (`engine.py`, e.g., OpenCodeEngine) de **dónde y cómo se ejecuta físicamente** el proceso.

Toda estrategia implementa el contrato unificado de 4 fases definido en `base.py`:
```text
provision()  ──>  execute(engine)  ──>  collect()  ──>  cleanup()
```

1. **`provision(task)`**: Prepara el espacio de trabajo en disco, valida la disponibilidad del runtime (ej. conectividad con Docker) y retorna un `RuntimeHandle`.
2. **`execute(handle, engine, task, prompt_override=None)`**: Orquesta la ejecución del motor streameando eventos NDJSON asíncronos (`CodegenEvent`) al frontend mediante `_stream_execution.py` (`stream_worker_events_with_timeout` y `await_remaining_events_and_worker`), reutilizando la sesión en remediaciones cuando `prompt_override` está presente.
3. **`collect(handle)`**: Inspecciona y recopila los archivos fuente generados en el workspace (`CodegenArtifacts` vía `collect_opencode_artifacts`).
4. **`cleanup(handle, retain_files)`**: Garantiza la liberación estricta de recursos (destrucción de contenedores, terminación de procesos y eliminación de archivos mediante `remove_workspace_if_not_retained` si `retain_files=False`).

## Catálogo de Estrategias

| Estrategia | Clase | Alias / Identificador | Descripción |
|:---|:---|:---|:---|
| **Local** | `LocalStrategy` | `local` | Subproceso directo en el host; solo desarrollo y **prohibido en producción** porque ejecuta código no confiable sin sandbox. |
| **Contenedor** | `ContainerStrategy` | `container`, `docker` | OpenCode en **1 contenedor persistente por corrida** (`kosmo-codegen-runner`, `sleep` + `exec_create`/`exec_start`) con `/workspace` bind, red opcional de `PostgresSandbox`, caps limitadas, `no-new-privileges`, `pids_limit`, `read_only`, `cap_drop=ALL` y una sola clave LLM. Soporta DooD con host root explícito. |
| **Cloud Sandbox** | `CloudSandboxStrategy` | `cloud` | Placeholder de integración para sandboxes remotos; no implementado end-to-end. |

## Selección y Configuración Dinámica
La estrategia activa se selecciona mediante la variable de entorno `CODEGEN_STRATEGY` en el `.env` o la configuración central (`settings.codegen_strategy`).

La fábrica `strategy_for(kind: str)` instancia la estrategia apropiada:
```python
from app.modules.codegen.strategies import strategy_for

# Instancia ContainerStrategy
strategy = strategy_for("container")
# O bien la estrategia local por defecto
strategy = strategy_for("local")
```

### Variables de Entorno Asociadas
```ini
# Estrategia activa: "local" | "container" | "docker" | "cloud"
CODEGEN_STRATEGY=container

# Opciones de contenedor runner
CODEGEN_CONTAINER_IMAGE=kosmo-codegen-runner:latest
CODEGEN_CONTAINER_CPUS=2.5
CODEGEN_CONTAINER_MEMORY=2.5g
CODEGEN_POSTGRES_CPUS=1.0
CODEGEN_POSTGRES_MEMORY=768m
CODEGEN_PKG_CACHE_VOLUME=kosmo_pkg_cache
CODEGEN_MAX_CONCURRENT=5
CODEGEN_MAX_CONCURRENT_PER_USER=2
CODEGEN_MAX_REMEDIATION_ATTEMPTS=2

# En Docker-out-of-Docker es obligatorio; el runner solo ve el subdirectorio del proyecto.
KOSMO_IN_CONTAINER=true
CODEGEN_HOST_WORKSPACE_ROOT=/ruta/en/el/host/a/generated_projects
```

## Estructura de Archivos Internos
- `__init__.py`: Exportaciones públicas y función fábrica `strategy_for`.
- `base.py`: Clase base abstracta `CodegenStrategy`.
- `local.py`: Implementación de ejecución local en host.
- `container.py`: Implementación de ejecución en contenedor Docker.
- `_container_runtime.py`: Detección de SO, cliente Docker (DooD vía socket Unix dedicado), resolución de volúmenes con `CODEGEN_HOST_WORKSPACE_ROOT` obligatorio, montaje del volumen de caché compartida `CODEGEN_PKG_CACHE_VOLUME` en `/kosmo-cache` (`bun`, `npm`, `uv`, `pip`), inyección de `OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS=600000`, `build_persistent_container_config`, `build_opencode_command` (preserva esfuerzo completo de razonamiento tanto en Pasada 0 como en remediaciones sin `--variant low`), `FORBIDDEN_ENV_KEYS`, límites/caps del runner y allowlist de credenciales. No monta el volumen completo de workspaces.
- `cloud.py`: Contrato placeholder; no usar como estrategia de producción hasta implementarlo.
