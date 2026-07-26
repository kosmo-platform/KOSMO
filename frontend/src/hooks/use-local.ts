import { useEffect, useRef, useState, useCallback } from "react";

/**
 * Reactive localStorage hook with cross-component sync via a custom
 * `kosmo:local` event (plus a synthetic `storage` event for cross-tab).
 *
 * Behavior:
 * - Hydrates from localStorage on mount.
 * - Persists on every change after hydration.
 * - Listens to `kosmo:local` events with `{ key, value }` to stay in sync.
 */
export function useLocal<T>(key: string, initial: T) {
  // Inicialización perezosa para cargar la caché local correcta de la llave inicial
  const [state, setState] = useState<{ key: string; v: T }>(() => {
    let v = initial;
    try {
      if (typeof window !== "undefined" && typeof localStorage !== "undefined") {
        const r = localStorage.getItem(key);
        if (r) v = JSON.parse(r) as T;
      }
    } catch {}
    return { key, v };
  });

  // Derived State (Estado Derivado)
  // Si detectamos durante el RENDER que la llave cambió, actualizamos el estado inmediatamente.
  // Esto previene un desgarro de datos (sangrado) donde los efectos corren con la llave nueva y valor viejo.
  if (state.key !== key) {
    let v = initial;
    try {
      if (typeof window !== "undefined" && typeof localStorage !== "undefined") {
        const r = localStorage.getItem(key);
        if (r) v = JSON.parse(r) as T;
      }
    } catch {}
    setState({ key, v });
  }

  // Valor final seguro para este render
  const v = state.key === key ? state.v : initial;

  const fromSync = useRef(false);

  // Efecto para escuchar cambios sincronizados externos (otras ventanas o eventos manuales)
  useEffect(() => {
    const onSync = (e: Event) => {
      const ce = e as CustomEvent<{ key: string; value: unknown }>;
      if (ce.detail?.key === key) {
        fromSync.current = true;
        setState({ key, v: ce.detail.value as T });
      }
    };
    window.addEventListener("kosmo:local", onSync as EventListener);
    return () => window.removeEventListener("kosmo:local", onSync as EventListener);
  }, [key]);

  // Efecto de persistencia (Guardado)
  useEffect(() => {
    // Protección vital: NUNCA guardamos si el estado en memoria no le pertenece a la llave actual.
    if (state.key !== key) return;
    if (fromSync.current) {
      fromSync.current = false;
      return;
    }

    try {
      if (typeof window !== "undefined") {
        localStorage.setItem(key, JSON.stringify(state.v));
      }
    } catch {}
    try {
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("kosmo:local", { detail: { key, value: state.v } }));
        window.dispatchEvent(
          new StorageEvent("storage", { key, newValue: JSON.stringify(state.v) }),
        );
      }
    } catch {}
  }, [key, state]);

  // Usamos una referencia a initial para no depender de él en el useCallback y mantener una identidad estable
  const initialRef = useRef(initial);
  initialRef.current = initial;

  // Wrapper para exponer la misma firma del hook antiguo pero con identidad de función estable
  const setV = useCallback(
    (newV: T | ((prev: T) => T)) => {
      setState((prev) => {
        // Si por alguna razón asíncrona se llama cuando prev.key ya no es key, aseguramos operar sobre el inicial.
        const currentV = prev.key === key ? prev.v : initialRef.current;
        const nextV = typeof newV === "function" ? (newV as (prev: T) => T)(currentV) : newV;
        return { key, v: nextV };
      });
    },
    [key],
  );

  return [v, setV] as const;
}
