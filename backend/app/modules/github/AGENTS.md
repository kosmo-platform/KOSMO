# `modules/github` — repositorios del usuario

Este módulo gestiona la integración con GitHub del usuario mediante OAuth 2.0 (almacenando el
token de acceso obtenido en `api_keys`) para consultar estado, listar/crear repositorios,
validar accesos y enviar o recuperar archivos mediante la API REST v3 de GitHub y Git nativo.

## Autenticación OAuth 2.0 y estado

- El usuario se conecta mediante OAuth Device Flow (`scope=repo read:user workflow`):
  - `POST /github/oauth/device/start`: pide los códigos a GitHub usando únicamente el Client ID público. Devuelve `authorization_id`, `user_code`, URL, expiración e intervalo; el `device_code` queda en el backend.
  - `POST /github/oauth/device/poll`: exige el mismo usuario, evita polling simultáneo y anticipado, respeta `slow_down`, valida permisos y guarda el token en `api_keys` sin devolverlo al navegador.
  - `POST /github/oauth/device/cancel`: cancela únicamente la autorización del usuario. Un nuevo inicio reemplaza el anterior.
  - `DELETE /github/disconnect`: cancela intentos pendientes y elimina la credencial de GitHub.
- `device_flow.py` conserva una autorización temporal por usuario en memoria con bloqueo de concurrencia. La instalación usa un único worker; tras reiniciar hay que pedir otro código. Antes de escalar a réplicas, compartir estado y bloqueo en almacenamiento común.
- No hay Client Secret, callback, `state`, popup ni `postMessage`. La app compartida se configura mediante `GITHUB_CLIENT_ID`; detalles en `docker/GITHUB_DEVICE_FLOW.md`.
- La OAuth App debe tener Device Flow activado y expiración de tokens desactivada; no se almacena un token temporal sin poder renovarlo.
- El token de GitHub vive en `api_keys.encrypted_keys` (Fernet); se obtiene **solo** con `ApiKeysService`. No se requiere migración de BD ya que reutiliza el almacenamiento cifrado existente.
- El vínculo repo↔proyecto vive en la BD: `projects.github_repo_name` + `projects.github_branch`
  (protegidos por RLS). Sus endpoints son `GET/PUT /projects/{id}/github-config` en
  `modules/projects/router.py` — al vincular validan contra GitHub con `GitHubService.validate_repo`.
- **No** se usa localStorage para repo/branch; el frontend consume `useProjectGithub`.

## Archivos

`router.py` (Device Flow y gestión de repos), `device_flow.py` (`GitHubDeviceFlowManager`), `schemas.py` y `service.py` (`GitHubService`: REST v3 + Git nativo).

```mermaid
sequenceDiagram
    participant FE as "Frontend (Settings / GitPanel)"
    participant BE as "github/router.py + device_flow.py"
    participant AK as "ApiKeysService (PBKDF2HMAC)"
    participant GH as "GitHub API / Git"
    FE->>BE: "POST /github/oauth/device/start"
    BE->>GH: "Solicita device_code + user_code (Client ID público)"
    FE->>BE: "POST /github/oauth/device/poll"
    BE->>AK: "Guarda token cifrado sin devolverlo al navegador"
    BE->>GH: "Codegen: prepare_workspace_repo / commit_and_push_workspace"
```

## Layout unificado del repositorio

`specs/project/{brief,roadmap,steering}.md`, `specs/project/manifest.json`,
`specs/{spec_id}/{overview,requirements,design,design_files,tasks,technical_requirements,design_doc,design_research,design_review}` (`.kosmo/` queda excluido vía `.gitignore`).
Es el mismo layout del workspace futuro del codegen; no introduzcas rutas nuevas sin actualizar
el mapeo BD↔GitHub en `GitPanelModal.tsx` y este documento.

## Reglas

- Obtén el token únicamente desde `ApiKeysService`; jamás del request, logs o variables no cifradas.
- `POST /github/repos` crea repositorios públicos. El servicio fija `private: false` y verifica la respuesta de GitHub antes de devolver el repositorio. Vincular un repositorio existente solo guarda su nombre y rama.
- `get_status` solo reporta `connected=true` con respuesta 200 real; errores tipados
  (`not_configured`, `unknown`; si GitHub responde 401 borra la clave y retorna `not_configured`).
- `push_files`: sin auto-create de repos, branch URL-encoded, retry en conflicto de ref (409/422)
  y soporte de borrados vía `deleted_paths` (entries con `sha: None`).
- `pull_files` baja todo `specs/**` (árbol recursivo + contents); `pull_project_specs` valida integridad vía `CodegenLock` (`423`/`409` con `locked_error_to_http_exception`) antes de escribir documentos. Además `fetch_repository_text_file`, `create_repository_file_if_missing` y `fetch_branch_head_commit_sha` centralizan las consultas/creaciones puntuales sobre Contents y Commits usadas por `deployments/render_automation.py`. El backend es quien hace el push/pull, nunca el navegador ni el agente LLM.
- Cualquier ruta nueva debe exigir `CurrentUser` y reflejarse en el cliente/hook frontend que la consume.

## Codegen (git nativo — backend)

- `prepare_workspace_repo(access_token, user_id, repo_name, branch, workspace_dir) -> bool`:
  garantiza `.git` en el workspace (clone `--depth 1` si está vacío; `init` + `remote add origin` si
  ya tiene archivos; fetch + reset --mixed a la rama remota conserva sus archivos y su
  historia). Devuelve True si clonó/creó (para el estado SSE "cloning").
- `commit_and_push_workspace(...)`: sanea el workspace, des-rastreando directorios `*.egg-info` previamente versionados (`git ls-files` + `git rm -rf --cached`), ejecuta `git add -A` +
  commit con identidad fija (`-c user.name=KOSMO -c user.email=kosmo@kosmo.local`,
  `--no-verify`) + `push --no-verify origin HEAD:{branch}`.
  Sin cambios → no crea commit (`no_changes: true`), pero siempre intenta subir HEAD
  y devuelve su SHA (permite reintentar un push fallido). Push rechazado (non-fast-forward) → error 409 limpio.
- `_run_git(args, cwd, token)`: el token viaja por `GIT_CONFIG_COUNT/KEY_0/VALUE_0`
  (`http.extraHeader`), nunca en argv/URL. Usa un entorno allowlist sin secretos del backend,
  `GIT_CONFIG_GLOBAL/SYSTEM` desactivados y `GIT_TERMINAL_PROMPT=0`.
- `_sanitize_git_workspace(ws)` y `_git_environment()` re-exportan la implementación compartida de `app/core/git_security.py`: antes de commit/push eliminan hooks, `core.hooksPath`,
  `fsmonitor`, `sshCommand`, filtros y credential helpers; rechazan `.git/config` symlink y filtran variables sensibles de `os.environ`.
  Commit y push usan `--no-verify`. El workspace generado nunca se confía.
- `push_files`/Git Data API queda **solo para el push manual de specs del `GitPanelModal`** (fuente navegador);
  el codegen no lo usa.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Autorización Device Flow y aislamiento:**
   - Todas las rutas exigen sesión de KOSMO y vinculan el intento al `CurrentUser.id`. Códigos de otro usuario, cancelados o consumidos no se aceptan. Una respuesta tardía no puede reconectar después de cancelar o desconectar.
2. **Protección de credenciales:**
   - `device_code` y token OAuth no se devuelven al frontend ni se incluyen en URLs/logs. La URL de verificación se valida contra `https://github.com/login/device`; los errores externos se convierten en mensajes locales controlados.
3. **Aislamiento de Tokens en Operaciones Git de Línea de Comandos:**
   - *Amenaza:* Exposición del Personal Access Token (PAT) de GitHub en la tabla global de procesos del sistema operativo (`ps aux`, Process Explorer) o en URLs remotas de Git.
   - *Prevención:* La función `_run_git` jamás inyecta el token en la URL ni en los argumentos de invocación (argv). Configura la variable de entorno `GIT_CONFIG_KEY_0="http.extraHeader"` y `GIT_CONFIG_VALUE_0="Authorization: Basic <base64>"` para que Git consuma la credencial de forma segura directamente de la memoria del proceso.
4. **Control de Frecuencia y Rate Limiting:**
   - *Amenaza:* Saturación de peticiones a la API de GitHub (agotamiento del límite por hora de 5,000 req/hr) y ataques de DoS.
   - *Prevención:* El router aplica cuotas de **10 peticiones por minuto** para creación de repositorios, pushes y pulls; **5 por minuto** para iniciar Device Flow, **60 por minuto** para consultar (con intervalo adicional por intento) y **15 por minuto** para cancelar o desconectar.
