# `kosmo/views` — pantallas de nivel aplicación

Estas vistas componen la navegación principal desde `routes/index.tsx`: `HomeView.tsx`, `MyWorkspaceView.tsx`, `NewProjectView.tsx`, `GlobalSettingsView.tsx`, `ProjectSettingsView.tsx`, `ProfileView.tsx` y `AboutView.tsx`.

## Responsabilidades por Vista

- `HomeView.tsx`: dashboard inicial con estado reciente y accesos rápidos.
- `MyWorkspaceView.tsx`: listado de proyectos (`specsCount`, estado `agents.configured`), bloqueo visual durante generación activa (`isGeneratingThis`) y toasts informativos en `CODEGEN_LOCK_MODE=blocking`.
- `NewProjectView.tsx`: alta de proyecto (sin límite fijo de proyectos), validación de nombre duplicado y selector `<ProjectLanguageField>`.
- `GlobalSettingsView.tsx`: 5 tabs (`General`, `API Keys`, `Coding Agents`, `Integrations`, `Global Monitoring`).
- `ProjectSettingsView.tsx`: tabs `General`, `Constitution`, `Repository` (`RepositoryTab` inline), `Coding Agents`, `Monitoring` y `Danger Zone`.

## Reglas

- Coordina navegación y composición; delega acceso a datos a hooks y UI compleja a componentes especializados.
- Preserva los estados de autorización/carga antes de acceder a proyecto, sesión o perfil.
- Mantén navegación por proyecto/spec coherente con `Workspace` y no dupliques su máquina de estado.
- `MyWorkspaceView` no muestra el filtro “Todas las etiquetas”; las etiquetas se editan solo en Project Settings → General.
- Project Settings mantiene las tabs General, Constitution (`StandardsTab`, solo lectura), Repository, Coding Agents, Monitoring y Danger Zone. La Constitución es `steering` por proyecto.
