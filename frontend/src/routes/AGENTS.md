# `src/routes` — navegación TanStack Router

Las rutas fuente definen el árbol navegable y sus layouts. `__root.tsx` establece el marco raíz; `index.tsx` y `auth.tsx` son las rutas de entrada/autenticación.

## Reglas

- Crea o cambia rutas aquí, nunca en `routeTree.gen.ts`.
- Mantén límites de autenticación y redirecciones coherentes con `useAuth` y la sesión activa.
- Delega la UI compleja a `components/kosmo/views` o `workspace`; las rutas deben orquestar, no duplicar módulos completos.
- Project Settings incluye General, Constitution, Repository, Coding Agents, Monitoring y Danger Zone; no elimines Constitution sin reemplazar el flujo `steering`.
- Ejecuta `bun run build` después de cambios de ruta para regenerar/verificar el árbol.
