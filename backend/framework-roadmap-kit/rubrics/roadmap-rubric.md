# Rúbrica de Evaluación de Calidad de Arquitectura del Roadmap

## Criterios Bloqueantes (Fail si no se cumple)

1. **Estructura e Identificación:**
   - El documento comienza con un título de producto (# Roadmap: [Nombre del Proyecto]).
   - Contiene la sección obligatoria "## Módulos (Specs)".

2. **Cantidad y Granularidad Modular:**
   - Se definen de 2 a 5 módulos funcionalmente coherentes.
   - Ningún módulo tiene nombres genéricos no vinculados al Brief (ej. "Módulo Genérico 1").

3. **Interacciones de Usuario de Alto Nivel:**
   - Cada módulo contiene el campo "**Interacciones de Usuario (Alto Nivel):**" con al menos 2 interacciones concretas de rol + acción + beneficio.

4. **Grafo de Dependencias (DAG Acíclico):**
   - Cada módulo declara sus dependencias explícitamente ("**Dependencias:** Ninguna." o lista con justificación).
   - Un módulo solo puede depender de módulos enumerados **antes** que él en el documento.
   - No existen ciclos ni dependencias circulares.

5. **Cobertura del Brief:**
   - La suma de las capacidades de los módulos cubre las capacidades clave identificadas en el Brief del proyecto.

6. **Herramienta de Guardado:**
   - El agente guardó exitosamente el artefacto ejecutando `save_roadmap`.
