# Rúbrica de Diseño Full-Stack

La evaluación combina comprobaciones mecánicas y revisión semántica. El middleware devuelve un objeto `DesignReviewEvent` después de cada intento.

## Regla de decisión

- **Aprobado**: puntuación total ≥ 85, ningún fallo bloqueante y validación de esquema correcta.
- **Reparar**: puntuación < 85 o fallo reparable; entregar instrucciones concretas y reintentar hasta tres veces en total.
- **Bloqueado**: ambigüedad o contradicción de requisitos, dependencia sin propietario o decisión de negocio que no puede inferirse. No gastar un intento corrigiendo el diseño.

## Comprobaciones mecánicas — todas obligatorias

1. `design.json` es válido contra `design.schema.json`.
2. Cada ID de criterio EARS presente en requisitos aparece en `traceability` y en `design.md`; no aparecen IDs inexistentes.
3. Todos los `component_ids`, `test_ids` y dependencias referenciados existen.
4. Cada componente tiene una entrada de plan de archivos; cada archivo tiene un único componente responsable.
5. Existe al menos un endpoint backend y cada ruta web declara sus estados obligatorios; cada endpoint declara autorización, request, response y errores.
6. Cada entidad declara propietario e invariantes. Si existe persistencia, existe una migración o una razón explícita de por qué no es necesaria.
7. Los diagramas Mermaid incluidos comienzan con una sintaxis permitida y no contienen estilos personalizados.

El fallo de cualquiera de estas comprobaciones es bloqueante hasta que se corrija.

## Puntuación semántica — 100 puntos

| Dimensión | Puntos | Se aprueba cuando |
|---|---:|---|
| Frontera y alcance | 20 | la propiedad, exclusiones, dependencias y revalidaciones impiden co-propiedad. |
| Cobertura y trazabilidad | 20 | cada requisito llega a UI/backend/datos que corresponda y a pruebas verificables. |
| Diseño web y UX | 15 | rutas, estados, accesibilidad/errores y transiciones dan un recorrido completo. |
| Backend y contratos | 15 | endpoints, casos de uso, validación, autorización y errores son implementables sin inferencia. |
| Datos y consistencia | 10 | entidades, propietario, invariantes, migraciones e índices o su exclusión están justificados. |
| Seguridad y operación | 10 | auth, authz, datos sensibles, logs/métricas y fallos externos están definidos al nivel necesario. |
| Ejecutabilidad | 10 | el plan de archivos y la dirección de dependencias permiten generar tareas acotadas y paralelizables. |

## Instrucciones para el juez LLM

1. Lee requisitos, overview, diseño Markdown y JSON. Evalúa contra los artefactos, no contra preferencias tecnológicas personales.
2. Informa como máximo cinco brechas, ordenadas por impacto. Para cada una incluye: `tipo`, `evidencia`, `requisito afectado`, `por qué impide implementación` y `reparación concreta`.
3. Marca `blocked` solamente si la reparación exige inventar un requisito, una decisión de negocio o propiedad entre specs.
4. Marca `repair` cuando el problema esté contenido en los artefactos de diseño: trazabilidad faltante, contrato incompleto, estados UI omitidos, prueba no derivada o estructura de archivos vaga.
5. Conserva las decisiones correctas; no pidas rediseño por estilo si el riesgo es aceptable.

## Mensajes de reparación esperados

```json
{
  "status": "repair",
  "score": 78,
  "blocking_gaps": [
    "El requisito 3.2 no tiene respuesta de error ni prueba de integración."
  ],
  "repair_instructions": [
    "Añade el error de autorización al endpoint create-order, enlázalo a 3.2 y añade una prueba de integración que compruebe el código HTTP y la envolvente."
  ]
}
```
