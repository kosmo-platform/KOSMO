# `modules/github` — repositorios del usuario

Este módulo gestiona la integración con GitHub del usuario mediante OAuth 2.0 (almacenando el
token de acceso obtenido en `api_keys`) para consultar estado, listar/crear repositorios,
validar accesos y enviar o recuperar archivos mediante la API REST v3 de GitHub y Git nativo.

## Autenticación OAuth 2.0 y estado

- El usuario se autentica vía 1-Click GitHub OAuth 2.0 (`scope=repo,read:user`):
  - `GET /github/oauth/authorize`: genera la URL de autorización con `state` cifrado (Fernet, TTL 15m), `user_id`, nonce y callback, sin JWT de sesión. Envía `GITHUB_REDIRECT_URI` explícitamente; en producción, los instaladores anteriores usan el primer origen CORS como respaldo.
  - `GET /github/oauth/callback`: valida el `state`, intercambia `code` por `access_token` (`gho_...`) ante GitHub, lo persiste en `api_keys.encrypted_keys["github"]` (Fernet) y responde HTML con `postMessage("KOSMO_GITHUB_OAUTH_SUCCESS")` cerrando el popup.
  - `DELETE /github/disconnect`: elimina la credencial de GitHub de `api_keys`.
- El token de GitHub vive en `api_keys.encrypted_keys` (Fernet); se obtiene **solo** con `ApiKeysService`. No se requiere migración de BD ya que reutiliza el almacenamiento cifrado existente.
- El vínculo repo↔proyecto vive en la BD: `projects.github_repo_name` + `projects.github_branch`
  (protegidos por RLS). Sus endpoints son `GET/PUT /projects/{id}/github-config` en
  `modules/projects/router.py` — al vincular validan contra GitHub con `GitHubService.validate_repo`.
- **No** se usa localStorage para repo/branch; el frontend consume `useProjectGithub`.

## Layout unificado del repositorio

`specs/project/{brief,roadmap,steering}.md`, `specs/project/manifest.json`,
`specs/{spec_id}/{overview,requirements,design,design_files,tasks,...}` (design como `design.json`).
Es el mismo layout del workspace futuro del codegen; no introduzcas rutas nuevas sin actualizar
el mapeo BD↔GitHub en `GitPanelModal.tsx` y este documento.

## Reglas

- Obtén el token únicamente desde `ApiKeysService`; jamás del request, logs o variables no cifradas.
- `get_status` solo reporta `connected=true` con respuesta 200 real; errores tipados
  (`not_configured`, `token_invalid`, `network_error`).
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
- `_run_git(args, cwd, token)`: el token de GitHub viaja por env `GIT_CONFIG_COUNT/KEY_0/VALUE_0`
  (`http.extraHeader`) — **nunca en argv (visible en ps) ni en URL**.
- `push_files`/Git Data API queda **solo para el push manual de specs del `GitPanelModal`** (fuente navegador);
  el codegen no lo usa.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Protección del Flujo OAuth 2.0 y Estado (State Nonce):**
   - *Amenaza:* Fuga de tokens de sesión JWT en logs de servidores proxy, historial de navegación o URLs de retorno de GitHub OAuth.
   - *Prevención:* El parámetro `state` en `service.py` (`get_oauth_authorize_url`) contiene exclusivamente un nonce criptográfico de alta entropía (`secrets.token_urlsafe(16)`), el `user_id` y marca de tiempo. No contiene el token de acceso JWT del usuario. El estado es validado y descifrado con Fernet imponiendo un TTL estricto de 15 minutos (900 segundos).
2. **Mitigación de Cross-Site Scripting (XSS) y PostMessage Spoofing:**
   - *Amenaza:* Inyección de HTML arbitrario mediante mensajes de error no saneados en la ventana emergente de callback (`/oauth/callback`) o captura de eventos por ventanas maliciosas debido al uso de `postMessage(..., "*")`.
   - *Prevención:* En `handle_oauth_callback`, todo mensaje de error se sanea con `html.escape()` en el árbol DOM y con `json.dumps()` en los scripts de JavaScript. El mensaje emitido a `window.opener` se envía explícitamente a los orígenes autorizados definidos en `settings.cors_origins` (restringiendo el uso de comodines abiertos `*`).
3. **Aislamiento de Tokens en Operaciones Git de Línea de Comandos:**
   - *Amenaza:* Exposición del Personal Access Token (PAT) de GitHub en la tabla global de procesos del sistema operativo (`ps aux`, Process Explorer) o en URLs remotas de Git.
   - *Prevención:* La función `_run_git` jamás inyecta el token en la URL ni en los argumentos de invocación (argv). Configura la variable de entorno `GIT_CONFIG_KEY_0="http.extraHeader"` y `GIT_CONFIG_VALUE_0="Authorization: Basic <base64>"` para que Git consuma la credencial de forma segura directamente de la memoria del proceso.
4. **Control de Frecuencia y Rate Limiting:**
   - *Amenaza:* Saturación de peticiones a la API de GitHub (agotamiento del límite por hora de 5,000 req/hr) y ataques de DoS.
   - *Prevención:* El router aplica cuotas de **10 peticiones por minuto** para autorizaciones OAuth, creación de repositorios, pushes y pulls; y **15 peticiones por minuto** para el procesamiento del callback y desconexión.
