# `modules/deployments` — despliegue a Render vía Blueprint (SIN API key)

Gestiona el estado del despliegue del código generado usando el **flujo Blueprint de
Render (1-Click)**, igual que hace BESSER: KOSMO no llama a la API de Render.

## Por qué sin API de Render

La creación programática de servicios (`POST /v1/services`) exige tarjeta registrada
(`402 PaymentRequired` documentado en el OpenAPI oficial), y además no permite crear
Blueprints. El flujo del dashboard (New → Blueprint o el enlace 1-Click
`https://render.com/deploy?repo=…`) crea servicios Free sin API key ni tarjeta: Render
lee el `render.yaml` del repo y provisiona los servicios. Por eso este módulo es SOLO
**gestor de estado**: no hay cliente HTTP a Render.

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

- **Persistencia normalizada**: El estado vive en `public.deployments`, con `project_id` único y FK a `projects(id)`. `DeploymentService._save` hace upsert directo con `get_sync_session`; `update_status` valida y persiste `status/urls/slug`. `repository.py` no es el camino de escritura del servicio.
- **Validación de URLs**: `DeploymentUpdateRequest` solo acepta claves `web`/`api` y valores `http://`/`https://`.
- **Sin secretos**: este flujo no guarda ninguna credencial de Render. El único requisito
  previo es GitHub (PAT, ya usado por codegen) + repo vinculado.
- **Render Blueprint**: con `CODEGEN_DB_ENGINE=sqlite` (default) despliega `sqlite:///./app.db` (`--workers 1` en Docker) sin bloque `databases:`, permitiendo múltiples proyectos en Render Free (nota: el disco del plan Free es efímero tras redeploys/reinicios). Con `CODEGEN_DB_ENGINE=postgres`, crea PostgreSQL Free (`databases:`) y conecta `DATABASE_URL` mediante `fromDatabase` (expira a los 30 días y Render Free limita a 1 BD gratuita). El contenedor ejecuta `alembic upgrade head` al arrancar; no hay `preDeployCommand` en Free. Para producción real se requiere plan pago o PostgreSQL externo.
- **Errores tipados**: `project_not_found` (404), `repo_not_linked` (400 en `mark_awaiting_blueprint`),
  `deployment_storage_error` (500). El resto del manejo de errores de Render es del
  usuario dentro del wizard (KOSMO no puede verlos sin API: por eso existe el estado
  `awaiting_blueprint` y el campo para pegar la URL).

## Endpoints

- `GET /projects/{project_id}/deployment` — `{deployment, deploy_url, expected_urls}`
  (deploy_url = enlace 1-Click; expected_urls = URLs deterministas).
- `PUT /projects/{project_id}/deployment` — body `{status: created|awaiting_blueprint|live,
  urls?: {web?, api?}}`. Con `status=live` y sin urls se asumen las deterministas.

## Reglas

- No reintroducir la API de Render en este módulo (requiere tarjeta + API key): si algún
  día se automatiza, que sea un módulo/cliente aparte explícitamente opt-in.
- `PUT /projects/{id}/deployment` usa `update_status` y devuelve estado, deploy_url y URLs esperadas; no existe `DeploymentService.update`.
- No inventar polling: con este flujo el estado solo cambia por acción del usuario.
- Cualquier cambio en los nombres de servicio del render.yaml (templates.py) debe
  actualizar `expected_urls_for` (las URLs deterministas dependen de ese contrato).

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Multi-Inquilino y Anti-IDOR en Despliegues:**
   - *Amenaza:* Un usuario malicioso podría alterar la URL de despliegue o consultar la configuración de repositorios de proyectos ajenos.
   - *Prevención:* `service.py` (`_project_row`) valida explícitamente que el proyecto exista y que `str(project.owner_id) == str(user_id)`. Intentos no autorizados arrojan un error 404 tipado.
2. **Control de Tasa en Cambios de Estado:**
   - *Amenaza:* Bombardeo de mutaciones falsas en el estado de despliegue.
   - *Prevención:* `PUT /projects/{project_id}/deployment` aplica un rate limit de **15 peticiones por minuto**, mientras que la lectura `GET` está acotada a **60 peticiones por minuto**.
3. **Ausencia de Secretos Externos:**
   - *Amenaza:* Filtración de API keys o credenciales administrativas de plataformas de computación en la nube (Render).
   - *Prevención:* Por diseño, KOSMO utiliza el flujo 1-Click Blueprint sin almacenar credenciales de infraestructura de terceros ni datos financieros en base de datos.
