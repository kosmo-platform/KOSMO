# `components/ui` — notificaciones globales (`sonner.tsx`)

Tras la limpieza del frontend, este directorio contiene **únicamente** `sonner.tsx` (wrapper de `Toaster` usando `sonner` y el tema activo de KOSMO). No mantiene primitivas Radix UI ni shadcn.

## Reglas

- Conserva la integración con `ThemeContext` y las notificaciones globales montadas desde `routes/__root.tsx`.
- No introduzcas llamadas API, estado de proyecto ni lógica de negocio aquí.
