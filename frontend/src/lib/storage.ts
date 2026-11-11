/* Centralized localStorage keys for KOSMO. */
import type { DocKey } from "./types";

export const generatedKey = (id: string) => `kosmo.project.${id}.generated`;

export function docKey(specId: string | null, doc: DocKey) {
  if (doc === "brief" || doc === "roadmap" || doc === "specs") return doc;
  return `${specId}.${doc}`;
}

/**
 * Limpia de localStorage todos los datos de sesión, proyectos y ejecuciones del usuario
 * al cerrar sesión, preservando únicamente las preferencias globales del navegador (idioma, tema, sidebar).
 */
export function clearUserSessionStorage(): void {
  if (typeof window === "undefined" || typeof localStorage === "undefined") return;

  const preservedKeys = new Set(["kosmo_lang", "kosmo_theme", "kosmo_sidebar_collapsed"]);

  const keysToRemove: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (!key) continue;

    // Preservar preferencias UI de cliente
    if (preservedKeys.has(key)) continue;

    if (key.startsWith("sb-")) continue;

    // Eliminar datos de proyectos, codegen, prompts, agentes y cachés de kosmo
    if (
      key.startsWith("kosmo.") ||
      key.startsWith("kosmo_") ||
      key.includes(".agents.") ||
      key.includes(".specs") ||
      key.includes(".generated")
    ) {
      keysToRemove.push(key);
    }
  }

  for (const k of keysToRemove) {
    try {
      localStorage.removeItem(k);
    } catch {
      /* ignore */
    }
  }
}
