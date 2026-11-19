# Módulo de Autenticación y Autorización — Guía para agentes (`backend/app/modules/auth/`)

## Responsabilidad

Este módulo gestiona la identidad de los usuarios, el registro, el inicio de sesión, la rotación de tokens JWT y la resolución del usuario actual (`CurrentUser`) en todas las solicitudes protegidas de KOSMO.

El sistema funciona de forma 100% autónoma en servidores locales, contenedores Docker u on-premise, respaldado por PostgreSQL y criptografía estándar (Bcrypt + PyJWT).

---

## Arquitectura del Módulo

```
backend/app/modules/auth/
├── AGENTS.md             # Esta guía técnica
├── __init__.py
├── dependencies.py       # Dependencia get_current_user y CurrentUser dataclass
├── models.py             # Modelos ORM: User (credenciales locales) y Profile (metadatos)
├── repository.py         # ProfileRepository (lectura y upsert de perfiles)
├── router.py             # Endpoints FastAPI: /register, /login, /refresh, /logout, /me
├── schemas.py            # Esquemas Pydantic: RegisterRequest, LoginRequest, AuthSessionResponse, etc.
├── service.py            # AuthService: orquesta la lógica delegando en el proveedor activo
└── providers/            # Implementaciones del patrón Strategy
    ├── __init__.py       # Exportaciones del paquete
    ├── base.py           # Interfaz abstracta BaseAuthProvider
    ├── local.py          # LocalAuthProvider (Bcrypt + PyJWT + PostgreSQL)
    └── factory.py        # Factoría get_auth_provider()
```

```mermaid
sequenceDiagram
    participant C as "Cliente / SPA"
    participant R as "auth/router.py"
    participant P as "LocalAuthProvider"
    participant DB as "users + profiles"
    C->>R: "POST /login"
    R->>P: "valida bcrypt"
    P->>DB: "lee User (is_active, token_version)"
    P-->>C: "Access JWT (HS256, 60m) + Cookie HttpOnly kosmo_refresh (7d)"
    C->>R: "POST /refresh (cookie)"
    R->>P: "incrementa token_version y rota refresh"
```

---

## Autenticación Local con PostgreSQL (`LocalAuthProvider`)

La clase `AuthService` y la dependencia `get_current_user` delegan en `BaseAuthProvider`:

```python
class BaseAuthProvider(ABC):
    def register(self, payload: RegisterRequest) -> AuthSessionResponse: ...
    def login(self, payload: LoginRequest) -> AuthSessionResponse: ...
    def get_user_from_token(self, token: str) -> CurrentUser: ...
    def refresh_token(self, refresh_token: str) -> AuthSessionResponse: ...
```

### Características de `LocalAuthProvider`
- **Almacenamiento:** Tabla `users` en la base de datos PostgreSQL.
- **Seguridad de contraseñas:** Hasheadas con `bcrypt` y sal aleatoria. Nunca se almacenan contraseñas en texto plano.
- **Tokens de Acceso:** JWT HS256 con `sub`, `role`, `type="access"`, `ver` (versión de sesión) y expiración configurable (`access_token_expire_minutes`, default: 60 minutos). Se envían en `Authorization: Bearer`.
- **Tokens de Refresco:** JWT `type="refresh"` con la misma `ver`, expiración de `refresh_token_expire_days` (default: 7 días) y rotación en cada uso. El refresh se entrega en cookie `HttpOnly` (`kosmo_refresh`), no en el almacenamiento del navegador.
- **Revocación:** `User.token_version` se incrementa en cada refresh; un token con `ver` anterior se rechaza. `get_user_from_token` consulta que el usuario exista, esté activo y conserve la versión.

---

## Modelos de Datos

- **`User` (`public.users`):**
  - `id`: UUID (Primary Key).
  - `email`: Text, Unique, Indexed.
  - `hashed_password`: Text, Nullable (permite futuras integraciones OAuth o usuarios migrados).
  - `role`: Text, Restringido por check constraint a `'user'` o `'admin'`.
  - `is_active`: Boolean, Default True.
  - `token_version`: Integer, Default 0; invalida access/refresh tokens al rotar sesión.
  - `created_at` / `updated_at`: Timestamps con zona horaria UTC.
- **`Profile` (`public.profiles`):**
  - Contiene los datos públicos del usuario: `id` (coincide con `User.id`), `display_name`, `avatar_url`, `role`.

---

## Inyección de Dependencias (`get_current_user`)

Cualquier endpoint que requiera autenticación debe declarar:

```python
@router.get("/mis-datos")
def mi_endpoint(current_user: CurrentUser = Depends(get_current_user)):
    return {"user_id": current_user.id, "email": current_user.email}
```

- Valida la cabecera `Authorization: Bearer <token>` y consulta usuario activo + `token_version`.
- Incorpora una **caché en memoria con TTL de 60 segundos** para evitar validar repetidamente el mismo token en peticiones concurrentes de la misma sesión. La rotación de refresh invalida versiones anteriores.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Defensa contra Ataques de Fuerza Bruta y Credential Stuffing:**
   - *Amenaza:* Intentos automatizados de adivinación de contraseñas o creación masiva de cuentas falsas (DoS por agotamiento de almacenamiento).
   - *Prevención:* `POST /register` y `POST /login` aplican un límite global de **60 peticiones por minuto** por IP/proxy y **10 intentos por minuto por cuenta**. `POST /refresh` está limitado a **30 peticiones por minuto**; `PATCH /me` a **30 peticiones por minuto**. `X-Forwarded-For` solo se confía desde `TRUSTED_PROXY_IPS`.
2. **Prevención de Inyección de Parámetros en Perfiles:**
   - *Amenaza:* Inyección de claves maliciosas o corrupción de datos al actualizar el perfil del usuario.
   - *Prevención:* `_upsert_profile` persiste el perfil exclusivamente mediante el ORM de SQLAlchemy y parámetros vinculados; no concatena valores de usuario en SQL.
3. **Validación Criptográfica y Revocación de Tokens JWT:**
   - *Amenaza:* Falsificación de tokens, reutilización de refresh tokens robados o acceso de cuentas desactivadas.
   - *Prevención:* `validate_production_secrets()` exige un `JWT_SECRET_KEY` de alta entropía (mínimo 32 caracteres) y `ENCRYPTION_KEY` en producción; el algoritmo está fijado a `HS256`. Access y refresh incluyen `type` y `ver`; el refresh rota e incrementa `User.token_version`. `get_current_user` comprueba usuario activo y versión.
4. **Política de contraseñas:**
   - Registro: mínimo 8 caracteres, máximo 128; sin exigir composición artificial.
   - Bcrypt utiliza como máximo 72 bytes de contraseña. Para contraseñas largas se debe limitar el input a 72 bytes o prehashear con SHA-256 antes de bcrypt.
