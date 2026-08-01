# Orquestación de `run_roadmap_agent`

## Precondiciones
1. El documento `brief` existe y ha sido generado previamente.
2. Se cuenta con un modelo resuelto válido (DeepSeek / OpenAI / Anthropic).
3. Las herramientas configuradas corresponden únicamente a la lista autorizada en `agent-tools.md`.

## Algoritmo de Orquestación

```text
async run_roadmap_agent(project_id, user_id, access_token):
    brief_content = await read_full_brief(project_id)
    ensure(brief_content is not empty)

    agent = create_agent(
        model=resolved_model,
        tools=[read_full_brief, save_roadmap],
        middleware=[
            RubricMiddleware(
                model=resolved_model,
                max_iterations=3,
                tools=[read_full_roadmap]
            ),
            SummarizationMiddleware(...)
        ],
        system_prompt=rendered_roadmap_system_prompt
    )

    result = await agent.invoke(...)
    return result
```

## Manejo de Iteraciones de Rúbrica
- El `RubricMiddleware` evalúa el documento guardado con `read_full_roadmap()`.
- Si el resultado es `needs_revision`, se realimenta al agente con las brechas detectadas (ej. "Módulo X depende de Módulo Y pero Y está definido después").
- El agente realiza hasta 3 intentos de corrección autónoma antes de finalizar.
