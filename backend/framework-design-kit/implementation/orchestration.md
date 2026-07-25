# Orquestación de `run_design_agent`

## Precondiciones

- El overview y los requisitos del módulo existen.
- Los requisitos están aprobados por una persona, o la solicitud incluye una opción de autoaprobación explícita y auditable.
- Las specs upstream declaradas por el roadmap tienen contratos finalizados, si el módulo depende de ellas.
- Existe una configuración de modelo válida y las herramientas se han limitado a la lista de `agent-tools.md`.

## Algoritmo de alto nivel

```text
async stream_design(project_id, spec_id, actor):
  authorize(actor, project_id, "generate_design")
  run = create_run(project_id, spec_id, phase="design")
  emit(design.started, run)

  context = snapshot_design_context(project_id, spec_id)
  ensure_preconditions(context)
  agent = create_design_agent(resolve_model(project_id), design_tools(context))

  for attempt in 1..3:
      result = await run_in_worker(agent, context, attempt, emit)
      draft = validate_and_save_draft(result, context)
      emit(design.draft_saved, draft)

      review = evaluate_design_rubric(context, draft)
      save_design_review(review)
      emit(design.rubric_evaluated, review)

      if review.status == "passed":
          final = finalize_design(spec_id, draft.version, review.version)
          emit(design.completed, final)
          return
      if review.status == "blocked":
          record_design_gap(spec_id, review.gap)
          emit(design.blocked, review)
          return

      context = context.with_repair(review.repair_instructions, draft)
      emit(design.repair_requested, review)

  emit(design.failed, reason="rubric attempts exhausted")
```

## Recomendación de implementación en LangChain

Construye un agente por ejecución con `create_agent(model=resolved_model, tools=scoped_tools, system_prompt=rendered_design_prompt, middleware=[...])`. Usa temperatura baja para limitar variación, pero conserva el proveedor y modelo concretos en el registro de ejecución.

Orden recomendado de middleware:

1. **RunContextMiddleware**: inyecta `project_id`, `spec_id`, idioma, snapshots y `run_id`; filtra herramientas por fase y permisos.
2. **SummarizationMiddleware**: conserva suficiente contexto para requisitos, restricciones y la última instrucción de reparación.
3. **ArtifactValidationMiddleware**: intercepta `save_design_draft`, valida el JSON Schema y rechaza referencias inexistentes.
4. **RubricMiddleware**: tras guardar el borrador, ejecuta comprobaciones mecánicas y el juez LLM; publica un `design.rubric_evaluated` sin exponer prompts internos.
5. **TelemetryMiddleware**: emite hitos SSE, latencia, uso de modelos, nombres de herramientas y errores seguros.

El `RubricMiddleware` no debe intentar modificar el artefacto por sí mismo. Entrega brechas al agente y permite un máximo de dos reparaciones después del primer borrador. Un cambio de requisitos durante una ejecución invalida el contexto y termina el run con `VERSION_CONFLICT`.

## SSE

Mantén el endpoint actual `POST /agents/projects/{project_id}/generate/stream` y usa `doc_key=design`. Cada evento debe tener `event`, `run_id`, `spec_id`, `timestamp` y un payload conforme a `design-review-event.schema.json` cuando corresponda.

Eventos que la UI debe mostrar:

- `design.started`: carga de contexto iniciada.
- `design.draft_saved`: borrador persistido y versión.
- `design.rubric_evaluated`: puntuación, estado y número de intento.
- `design.repair_requested`: lista acotada de correcciones.
- `design.blocked`: pregunta que requiere decisión humana.
- `design.completed` o `design.failed`: estado final y enlaces de artefactos.

No envíes el razonamiento interno del modelo ni contenido sensible por SSE; transmite estados, decisiones y referencias de artefacto.

## Decisiones que deben requerir intervención humana

- Contradicciones entre criterios EARS.
- Propiedad de datos compartidos entre dos specs.
- Selección de un proveedor de pago, identidad u otra dependencia con impacto comercial.
- Requisitos de retención, privacidad o cumplimiento no especificados.
- Una frontera que mezcle dos capacidades independientes y deba dividirse en specs.
