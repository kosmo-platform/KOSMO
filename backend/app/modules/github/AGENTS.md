# `modules/github` — repositorios del usuario

Este módulo usa la clave GitHub cifrada del usuario para consultar estado, listar/crear repositorios y enviar o recuperar archivos mediante la API de GitHub.

## Reglas

- Obtén el token únicamente desde `ApiKeysService`; jamás del request, logs o variables no cifradas.
- Conserva timeouts, manejo de errores HTTP y respuestas Pydantic; no expongas el detalle completo de una respuesta remota que pudiera contener datos sensibles.
- Una operación que cree repositorio o actualice una rama es un efecto externo material: valida explícitamente sus payloads y conserva el mensaje/branch del usuario.
- Cualquier nueva ruta debe exigir `CurrentUser` y debe reflejarse en el cliente/hook frontend que la consume.
