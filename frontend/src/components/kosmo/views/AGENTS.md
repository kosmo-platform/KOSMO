# `kosmo/views` — pantallas de nivel aplicación

Estas vistas componen inicio, workspace, perfil, creación de proyecto y ajustes globales/de proyecto. Son el límite de presentación entre rutas y áreas especializadas.

## Reglas

- Coordina navegación y composición; delega acceso a datos a hooks y UI compleja a componentes especializados.
- Preserva los estados de autorización/carga antes de acceder a proyecto, sesión o perfil.
- Mantén navegación por proyecto/spec coherente con `Workspace` y no dupliques su máquina de estado.
