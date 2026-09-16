# Subsistema de Estrategias de Generación de Código (`codegen/strategies/`)

## Propósito y Arquitectura
Este paquete implementa el patrón de diseño **Strategy** para desacoplar **el motor de generación** (`engine.py`, e.g., OpenCodeEngine) de **dónde y cómo se ejecuta físicamente** el proceso.

Toda estrategia implementa el contrato unificado de 4 fases definido en `base.py`:
```text
provision()  ──>  execute(engine)  ──>  collect()  ──>  cleanup()
```

1. **`provision(task)`**: Prepara el espacio de trabajo en disco, valida la disponibilidad del runtime (ej. conectividad con Docker) y retorna un `RuntimeHandle`.
2. **`execute(handle, engine, task)`**: Orquesta la ejecución del motor streameando eventos NDJSON asíncronos (`CodegenEvent`) al frontend.
3. **`collect(handle)`**: Inspecciona y recopila los archivos fuente generados en el workspace (`CodegenArtifacts`).
4. **`cleanup(handle, retain_files)`**: Garantiza la liberación estricta de recursos (destrucción de contenedores, terminación de procesos y eliminación de archivos si la retención está configurada como `delete`).

## Catálogo de Estrategias

| Estrategia | Clase | Alias / Identificador | Descripción |
|:---|:---|:---|:---|
| **Local** | `LocalStrategy` | `local` | Ejecuta OpenCode como subproceso directo en el host del backend. Rápido y sin dependencias externas complejas. |
| **Contenedor** | `ContainerStrategy` | `container`, `docker` | Ejecuta OpenCode dentro de un contenedor efímero aislado (`kosmo-codegen-runner`), montando el workspace vía volumen bind. Protege el host y soporta Docker-out-of-Docker (DooD). |
| **Cloud Sandbox** | `CloudSandboxStrategy` | `cloud` | Firma para entornos sandbox remotos administrados (ej. Daytona, E2B, Modal). |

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
CODEGEN_CONTAINER_CPUS=2.0
CODEGEN_CONTAINER_MEMORY=4g

# En entornos Docker-out-of-Docker (backend corriendo en contenedor)
KOSMO_IN_CONTAINER=true
CODEGEN_HOST_WORKSPACE_ROOT=/ruta/en/el/host/a/generated_projects
```

## Estructura de Archivos Internos
- `__init__.py`: Exportaciones públicas y función fábrica `strategy_for`.
- `base.py`: Clase base abstracta `CodegenStrategy`.
- `local.py`: Implementación de ejecución local en host.
- `container.py`: Implementación de ejecución en contenedor Docker.
- `_container_runtime.py`: Módulo privado para detección de sistema operativo, resolución de socket Docker/pipes, mapeo de volúmenes host/DooD y sanitización estricta de variables de entorno (filtrando credenciales de bases de datos y tokens de auth).
- `cloud.py`: Declaración y contratos para futuros proveedores cloud.
