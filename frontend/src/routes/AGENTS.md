# `src/routes` — navegación TanStack Router

Las rutas fuente definen el árbol navegable y sus layouts:
- `__root.tsx`: monta `QueryClientProvider`, `AuthProvider`, `<CodeGenerationWidget />`, `<CodeGenDetailModal />`, `<Toaster />`, `NotFoundComponent` y `ErrorComponent` (`reportLovableError`).
- `auth.tsx`: login y registro local.
- `index.tsx`: máquina de estados de vista (`HomeView`, `MyWorkspaceView`, `NewProjectView`, `ProfileView`, `AboutView`, `GlobalSettings`, `ProjectSettings`, `Workspace`), `resumeFromServer()`, guard de bloqueo codegen que expulsa a `my-workspace`, sidebar colapsable con `ProjectTree`, switcher tema/idioma, `<ProjectTranslationModal />` y `globalToast`.

```mermaid
flowchart TD
    R["__root.tsx (Providers + Widget Codegen + Toaster)"] --> AU["/auth (auth.tsx)"]
    R --> IX["/ (index.tsx)"]
    IX -->|"codegen blocking activo"| MW["MyWorkspaceView (bloqueo visual)"]
    IX --> VW["HomeView | NewProject | Settings | Workspace | Profile | About"]
```

## Reglas

- Crea o cambia rutas aquí, nunca en `routeTree.gen.ts`.
- Mantén límites de autenticación y redirecciones coherentes con `useAuth` y la sesión activa.
- Delega la UI compleja a `components/kosmo/views` o `workspace`; las rutas deben orquestar, no duplicar módulos completos.
- Project Settings incluye General, Constitution, Repository, Coding Agents, Monitoring y Danger Zone; no elimines Constitution sin reemplazar el flujo `steering`.
- Ejecuta `bun run build` después de cambios de ruta para regenerar/verificar el árbol.
