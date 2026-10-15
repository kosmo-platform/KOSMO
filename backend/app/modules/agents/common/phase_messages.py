class DiscoveryPhaseMessages:
    STAGE = "Brief"
    ROLE = "Creador"
    LOADING_PROJECT_CONTEXT = "Paso 1: Cargando datos del proyecto y contexto inicial..."
    SAVING_BRIEF = "Paso 3: Persistiendo Discovery Brief en la base de datos..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Discovery Brief listo."
    LLM_INVOCATION_ERROR = "[run_discovery_agent] LLM invocation error: %s"

    @staticmethod
    def drafting(project_name: str) -> str:
        return f"Paso 2: Redactando Discovery Brief para '{project_name}'..."

    @staticmethod
    def empty_response_error(provider: str, model_name: str) -> str:
        return f"El proveedor {provider} ({model_name}) no devolvió contenido para el Discovery Brief."


class RoadmapPhaseMessages:
    STAGE = "Roadmap"
    ROLE = "Creador"
    LOADING_BRIEF = "Paso 1: Cargando Discovery Brief de producto..."
    MISSING_BRIEF_ERROR = "No se puede generar el Roadmap: falta el Discovery Brief de producto. Genera la fase de Discovery primero."
    DRAFTING_ROADMAP = "Paso 2: Sintetizando arquitectura de módulos y Roadmap..."
    SAVING_ROADMAP = "Paso 3: Persistiendo Roadmap en la base de datos..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Roadmap estructurado listo."
    LLM_INVOCATION_ERROR = "[run_roadmap_agent] LLM invocation error: %s"

    @staticmethod
    def empty_response_error(provider: str, model_name: str) -> str:
        return f"El proveedor {provider} ({model_name}) no devolvió contenido para el Roadmap."


class SpecsPhaseMessages:
    STAGE = "Specs"
    ROLE = "Creador"
    LOADING_ROADMAP = "Paso 1: Cargando Roadmap y descomposición de arquitectura..."
    MISSING_ROADMAP_ERROR = "No se puede descomponer especificaciones: falta el Roadmap del proyecto. Genera la fase de Roadmap primero."
    DECOMPOSING_SPECS = "Paso 2: Descomponiendo especificaciones y árbol de dependencias..."
    PERSISTING_SPECS = "Paso 3: Sincronizando módulos y dependencias relacionales en la base de datos..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Especificaciones listas."
    EMPTY_SPECS_ERROR = "No se pudieron generar o parsear especificaciones válidas."
    LLM_INVOCATION_ERROR = "[run_specs_agent] LLM invocation error: %s"


class OverviewPhaseMessages:
    STAGE = "Overview"
    ROLE = "Creador"
    PREFETCH_CONTEXT = "Paso 1: Pre-cargando contexto de arquitectura, Steering y spec..."
    MISSING_ROADMAP_ERROR = "No se puede generar el Overview: falta el Roadmap maestro del proyecto. Genera la fase de Roadmap primero."
    SAVING_OVERVIEW = "Paso 3: Persistiendo Overview técnico en la base de datos..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Overview de módulo listo."
    LLM_INVOCATION_ERROR = "[run_overview_agent] LLM invocation error: %s"

    @staticmethod
    def drafting(spec_name: str) -> str:
        return f"Paso 2: Generando Overview técnico y contexto de arquitectura para '{spec_name}'..."

    @staticmethod
    def empty_response_error(provider: str, model_name: str) -> str:
        return f"El proveedor {provider} ({model_name}) no devolvió contenido para el Overview."


class RequirementsPhaseMessages:
    STAGE = "Requirements"
    ROLE = "Creador"
    PREFETCH_CONTEXT = "Paso 1: Pre-cargando contexto de arquitectura, Steering y spec..."
    MISSING_OVERVIEW_ERROR = "No se puede generar requisitos: falta el Overview técnico del módulo. Genera la fase de Overview primero."
    SAVING_REQUIREMENTS = "Paso 3: Persistiendo Requisitos en la base de datos..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Requisitos de módulo listos."
    LLM_INVOCATION_ERROR = "[run_requirements_agent] LLM invocation error: %s"

    @staticmethod
    def drafting(spec_name: str) -> str:
        return f"Paso 2: Redactando Requisitos formales (EARS) y criterios de aceptación para '{spec_name}'..."

    @staticmethod
    def empty_response_error(provider: str, model_name: str) -> str:
        return f"El proveedor {provider} ({model_name}) no devolvió contenido para los Requisitos."


class DesignPhaseMessages:
    STAGE = "Design"
    ROLE = "Creador"
    PREFETCH_CONTEXT = "Paso 1: Pre-cargando contexto de arquitectura, Steering y spec..."
    MISSING_REQUIREMENTS_ERROR = "No se puede generar el diseño técnico: faltan los Requisitos del módulo. Genera la fase de Requisitos primero."
    SAVING_ARTIFACTS = "Paso 3: Persistiendo artefactos de diseño (Árbol de Directorios y Diagrama de Clases)..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Diseño de módulo listo."
    INVALID_ARTIFACTS_ERROR = "El modelo no generó artefactos de diseño válidos (árbol de archivos o clases)."
    LLM_INVOCATION_ERROR = "[run_design_agent] LLM invocation error: %s"

    @staticmethod
    def drafting(spec_name: str) -> str:
        return f"Paso 2: Diseñando Árbol de Directorios y Diagrama de Clases para '{spec_name}'..."


class TasksPhaseMessages:
    STAGE = "Tasks"
    ROLE = "Creador"
    PREFETCH_CONTEXT = "Paso 1: Pre-cargando contexto de arquitectura, diseño técnico y requisitos..."
    MISSING_DESIGN_ERROR = "No se puede generar tareas: falta el diseño técnico (diagrama de clases o árbol de directorios). Genera la fase de Diseño primero."
    SAVING_TASKS = "Paso 3: Persistiendo tareas de implementación en la base de datos..."
    COMPLETED = "Paso 4: Validación Fast-Path aprobada exitosamente (0ms). Tareas de implementación listas."
    LLM_INVOCATION_ERROR = "[run_tasks_agent] LLM invocation error: %s"

    @staticmethod
    def drafting(spec_name: str) -> str:
        return f"Paso 2: Descomponiendo tareas atómicas de implementación para '{spec_name}'..."

    @staticmethod
    def empty_response_error(provider: str, model_name: str) -> str:
        return f"El proveedor {provider} ({model_name}) no devolvió contenido para las Tareas."
