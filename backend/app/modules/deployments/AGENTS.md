# `modules/deployments` — despliegue a Render vía Blueprint

Gestiona el despliegue del código generado mediante el asistente de Render o la creación automática de Blueprints desde KOSMO.

## Asistente de Render

La creación programática de servicios (`POST /v1/services`) exige tarjeta registrada
(`402 PaymentRequired` documentado en el OpenAPI oficial), y además no permite crear
Blueprints. El flujo manual del dashboard (New → Blueprint o el enlace 1-Click
`https://render.com/deploy?repo=…`) crea servicios Free sin API key ni tarjeta: Render
lee el `render.yaml` del repo y aprovisiona los servicios.

## Flujo

```mermaid
sequenceDiagram
    participant CG as "codegen -> GitHub"
    participant FE as "Frontend (CodeGenView)"
    participant BE as "deployments (GET/PUT)"
    participant RN as "Render Blueprint (1-Click)"
    CG->>CG: "render.yaml + Dockerfile deterministas -> push"
    FE->>BE: "PUT /deployment {status: awaiting_blueprint}"
    FE->>RN: "Abre render.com/deploy?repo=..."
    RN-->>FE: "Crea servicios Free + autoDeploy"
    FE->>BE: "PUT /deployment {status: live, urls}"
```

- Las URLs son **deterministas** desde el slug del repo: `{slug}-api.onrender.com` /
  `{slug}-web.onrender.com` (coinciden con los nombres de servicio del render.yaml
  generado). El front las pre-llena para que el usuario solo confirme.
- El wizard es **por repo y una sola vez**: repetir el enlace no duplica servicios
  (Render detecta el repo ya vinculado). La conexión GitHub↔Render es una vez por cuenta.
- Estados: `created` (sin desplegar) → `awaiting_blueprint` (abrió el 1-Click) →
  `live` (URL confirmada).

## Decisiones de diseño (respetarlas)

- **Persistencia y resolución de estado**: El estado vive en `public.deployments`, con `project_id` único y FK a `projects(id)`. `DeploymentService.resolve_project_deployment_state` centraliza la lectura de estado, detección `track_existing`, fallbacks ante errores transitorios de Render y `sync_live_snapshot`; `DeploymentService._save_deployment_status` persiste `status/urls/slug` directamente con `get_sync_session` (manteniendo `router.py` como controlador HTTP delgado).
- **Delegación de GitHub REST API**: `render_automation.py` delega las consultas y escrituras puntuales de archivos/commits en `GitHubService` (`fetch_repository_text_file`, `create_repository_file_if_missing`, `fetch_branch_head_commit_sha`) y construye enlaces con `RENDER_DASHBOARD_BASE_URL`.
- **Validación de URLs**: `DeploymentUpdateRequest` solo acepta claves `web`/`api` y valores `http://`/`https://`.
- El asistente se puede abrir sin clave de Render. Si el usuario conecta su workspace,
  KOSMO puede detectar y consultar los servicios existentes con una clave de lectura.
- **Render Blueprint**: con `CODEGEN_DB_ENGINE=sqlite` (default) despliega `sqlite:///./app.db` (`--workers 1` en Docker) sin bloque `databases:`, permitiendo múltiples proyectos en Render Free (nota: el disco del plan Free es efímero tras redeploys/reinicios). Con `CODEGEN_DB_ENGINE=postgres`, crea PostgreSQL Free (`databases:`) y conecta `DATABASE_URL` mediante `fromDatabase` (expira a los 30 días y Render Free limita a 1 BD gratuita). El contenedor ejecuta `alembic upgrade head` al arrancar; no hay `preDeployCommand` en Free. Para producción real se requiere plan pago o PostgreSQL externo.
- **Estados del asistente**: con una clave de Render, KOSMO busca los servicios de la web y la
  API por sus nombres y comprueba el repositorio, la rama y el commit. La confirmación
  manual de la URL está disponible cuando Render no está conectado.

## Endpoints

- `GET /projects/{project_id}/deployment` — `{deployment, deploy_url, expected_urls}`
  (deploy_url = enlace 1-Click; expected_urls = URLs deterministas).
- `PUT /projects/{project_id}/deployment` — body `{status: created|awaiting_blueprint|live,
  urls?: {web?, api?}}`. Con `status=live` y sin urls se asumen las deterministas.
- `POST /projects/{project_id}/deployment/render` — inicia el despliegue automático con la clave de Render guardada en Integraciones.

## Despliegue automático

- `render_client.py` usa los endpoints de Blueprints del CLI oficial de Render, en acceso anticipado. `render_automation.py` guarda el vínculo al Blueprint en `deployments.render_blueprint` por proyecto y workspace. La clave de Render se gestiona con el almacenamiento cifrado de `api_keys`.
- Codegen publica `render.automatic.yaml` con recursos Free. Un proyecto anterior puede añadirlo al desplegar si su `render.yaml` coincide con una plantilla de KOSMO. Se comprueba la plantilla exacta del commit planificado antes de aprobar.
- Los servicios se reconstruyen con cada push si el repositorio está vinculado a Render como proveedor Git. Se desactiva la sincronización automática de infraestructura. Las URLs se muestran cuando Render informa que la web y la API están en vivo con el mismo commit y coinciden con el Blueprint que configura la regla `/api`.
- Ambos Blueprints configuran `autoDeployTrigger: commit` sin filtrar rutas. El estado compara el commit de ambos servicios con la punta de la rama de GitHub cuando hay una credencial disponible. La vista se refresca al volver de Render y al publicar una especificación.

## Reglas

- Mantén el cliente de Render separado y permite el despliegue automático solo con una clave aportada por el usuario y una acción explícita de despliegue.
- `PUT /projects/{id}/deployment` usa `update_status` y devuelve estado, deploy_url y URLs esperadas; no existe `DeploymentService.update`.
- Usa la API pública de servicios para seguir un despliegue creado en el asistente. La detección es de solo lectura y no necesita acceso anticipado a Blueprints.
- Cualquier cambio en los nombres de servicio del render.yaml (templates.py) debe
  actualizar `build_expected_render_urls` (las URLs deterministas dependen de ese contrato).

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Multi-Inquilino y Anti-IDOR en Despliegues:**
   - *Amenaza:* Un usuario malicioso podría alterar la URL de despliegue o consultar la configuración de repositorios de proyectos ajenos.
   - *Prevención:* `service.py` (`_load_project_and_deployment_record`) valida explícitamente que el proyecto exista y que `str(project.owner_id) == str(user_id)`. Intentos no autorizados arrojan un error 404 tipado.
2. **Control de Tasa en Cambios de Estado:**
   - *Amenaza:* Bombardeo de mutaciones falsas en el estado de despliegue.
   - *Prevención:* `PUT /projects/{project_id}/deployment` aplica un rate limit de **15 peticiones por minuto**, mientras que la lectura `GET` está acotada a **60 peticiones por minuto**.
3. **Aislamiento de credenciales:**
   - *Amenaza:* Filtración de API keys o credenciales administrativas de plataformas de computación en la nube (Render).
   - *Prevención:* La clave del flujo automático se cifra por usuario, se utiliza en backend y se envía solo a la API oficial de Render. El flujo manual funciona sin clave de Render.
