# `modules/github` — repositorios del usuario

Este módulo usa la clave GitHub cifrada del usuario (PAT, provider `github` de `api_keys`) para
consultar estado, listar/crear repositorios, validar accesos y enviar o recuperar archivos
mediante la API REST v3 de GitHub.

## Estado y ubicación del vínculo

- El PAT vive en `api_keys.encrypted_keys` (Fernet); se obtiene **solo** con `ApiKeysService`.
- El vínculo repo↔proyecto vive en la BD: `projects.github_repo_name` + `projects.github_branch`
  (protegidos por RLS). Sus endpoints son `GET/PUT /projects/{id}/github-config` en
  `modules/projects/router.py` — al vincular validan contra GitHub con `GitHubService.validate_repo`.
- **No** se usa localStorage para repo/branch; el frontend consume `useProjectGithub`
  (hay una mini-migración one-time del vínculo legacy).

## Layout unificado del repositorio

`specs/project/{brief,roadmap,steering}.md`, `specs/project/manifest.json`,
`specs/{spec_id}/{overview,requirements,design,design_files,tasks,...}` (design como `design.json`).
Es el mismo layout del workspace futuro del codegen; no introduzcas rutas nuevas sin actualizar
el mapeo BD↔GitHub en `GitPanelModal.tsx` y este documento.

## Reglas

- Obtén el token únicamente desde `ApiKeysService`; jamás del request, logs o variables no cifradas.
- `get_status` solo reporta `connected=true` con respuesta 200 real; errores tipados
  (`not_configured`, `pat_invalid`, `network_error`).
- `push_files`: sin auto-create de repos, branch URL-encoded, retry en conflicto de ref (409/422)
  y soporte de borrados vía `deleted_paths` (entries con `sha: None`).
- `pull_files` baja todo `specs/**` (árbol recursivo + contents); el backend es quien hace el
  push/pull, nunca el navegador ni el agente LLM.
- Cualquier ruta nueva debe exigir `CurrentUser` y reflejarse en el cliente/hook frontend que la consume.

## Codegen (git nativo — backend)

- `prepare_workspace_repo(access_token, user_id, repo_name, branch, workspace_dir) -> bool`:
  garantiza `.git` en el workspace (clone `--depth 1` si está vacío; `init` + `remote add origin` si
  ya tiene archivos). Devuelve True si clonó/creó (para el estado SSE "cloning").
- `commit_and_push_workspace(...)`: `git add -A` (detecta borrados/renombres automáticamente) +
  commit con identidad fija (`-c user.name=KOSMO -c user.email=kosmo@kosmo.local`) + `push origin HEAD:{branch}`.
  Sin cambios → no crea commit (`no_changes: true`). Push rechazado (non-fast-forward) → error 409 limpio.
- `_run_git(args, cwd, token)`: el PAT viaja por env `GIT_CONFIG_COUNT/KEY_0/VALUE_0`
  (`http.extraHeader`) — **nunca en argv (visible en ps) ni en URL**.
- `push_files`/Git Data API queda **solo para el push manual de specs del `GitPanelModal`** (fuente navegador);
  el codegen no lo usa.
