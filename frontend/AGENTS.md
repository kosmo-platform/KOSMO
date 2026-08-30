# Frontend — guía para agentes

## Responsabilidad

`frontend/` es una aplicación React 19 sobre TanStack Start/Router y Vite. Presenta el workspace SDD-PIIF, autentica con Supabase y consume la API FastAPI por medio de hooks y un cliente centralizado.

## Estructura

- `src/routes/`: definición de rutas y límites de página.
- `src/components/kosmo/`: UI de producto organizada por dominio.
- `src/components/ui/`: primitivas UI reutilizables.
- `src/hooks/`: acceso a datos, sesión y estado derivado con React Query.
- `src/lib/`: cliente API, tipos, constantes, parsers y utilidades.
- `src/integrations/supabase/`: clientes e integración de autenticación.
- `supabase/migrations/`: migraciones locales de la integración de frontend.

El flujo de generación de código (fase Code) usa `useCodeGen` (singleton global) → `streamCodeGen`
(SSE a `/codegen/...`) con barra indeterminada (sin porcentaje) y errores de preflight visibles en `CodeGenView`.

## Reglas

- Respeta el alias `@/`, tipos TypeScript y separación entre presentación, hooks y cliente HTTP.
- No edites `src/routeTree.gen.ts`; modifica `src/routes/` y deja que la herramienta regenere el árbol.
- Usa los hooks y `apiClient` existentes en vez de llamadas `fetch` dispersas.
- Toda vista con datos remotos debe cubrir carga, vacío, error y éxito. No muestres credenciales o errores internos crudos.
- Las cadenas nuevas visibles al usuario deben pasar por i18n y mantener español/inglés sincronizados.

## Validación

```powershell
bun run lint
bun run build
```

Ejecuta desde esta carpeta. El build también verifica TypeScript y el árbol de rutas generado.
