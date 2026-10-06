# Módulo de Autenticación y Autorización — Guía para agentes (`backend/app/modules/auth/`)

## Responsabilidad

Este módulo gestiona la identidad de los usuarios, el registro, el inicio de sesión, la rotación de tokens JWT y la resolución del usuario actual (`CurrentUser`) en todas las solicitudes protegidas de KOSMO.

El sistema funciona de forma 100% autónoma en servidores locales, contenedores Docker u on-premise, respaldado por PostgreSQL y criptografía estándar (Bcrypt + PyJWT).

---

## Arquitectura del Módulo

```
backend/app/modules/auth/
├── AGENTS.md             # Esta guía técnica
├── dependencies.py       # Dependencia get_current_user y CurrentUser dataclass
├── models.py             # Modelos ORM: User (credenciales locales) y Profile (metadatos)
├── router.py             # Endpoints FastAPI: /register, /login, /refresh, /me
├── schemas.py            # Esquemas Pydantic: RegisterRequest, LoginRequest, AuthSessionResponse, etc.
├── service.py            # AuthService: orquesta la lógica delegando en el proveedor activo
└── providers/            # Implementaciones del patrón Strategy
    ├── __init__.py       # Exportaciones del paquete
    ├── base.py           # Interfaz abstracta BaseAuthProvider
    ├── local.py          # LocalAuthProvider (Bcrypt + PyJWT + PostgreSQL)
    └── factory.py        # Factoría get_auth_provider()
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
- **Tokens de Acceso:** JWT firmados con algoritmo HS256 utilizando `settings.jwt_secret_key`, con expiración corta configurable (`access_token_expire_minutes`, default: 60 minutos).
- **Tokens de Refresco:** JWT con payload `type="refresh"`, con expiración prolongada (`refresh_token_expire_days`, default: 7 días), renovables mediante `POST /api/v1/auth/refresh`.

---

## Modelos de Datos

- **`User` (`public.users`):**
  - `id`: UUID (Primary Key).
  - `email`: Text, Unique, Indexed.
  - `hashed_password`: Text, Nullable (permite futuras integraciones OAuth o usuarios migrados).
  - `role`: Text, Restringido por check constraint a `'user'` o `'admin'`.
  - `is_active`: Boolean, Default True.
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

- Valida la cabecera `Authorization: Bearer <token>`.
- Incorpora una **caché en memoria con TTL de 60 segundos** para evitar validar repetidamente el mismo token en peticiones concurrentes de la misma sesión.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Defensa contra Ataques de Fuerza Bruta y Credential Stuffing:**
   - *Amenaza:* Intentos automatizados de adivinación de contraseñas o creación masiva de cuentas falsas (DoS por agotamiento de almacenamiento).
   - *Prevención:* Los endpoints `POST /register` y `POST /login` aplican rate limiting estricto de **10 peticiones por minuto**. Las operaciones de rotación de tokens `POST /refresh` y actualización de perfil `PATCH /me` están limitadas a **30 peticiones por minuto**.
2. **Prevención de Inyección de Parámetros JSON en Perfiles:**
   - *Amenaza:* Inyección de claves maliciosas o corrupción de JSON al actualizar metadatos del usuario (`display_name`) en la tabla de compatibilidad `auth.users`.
   - *Prevención:* En `service.py` (`_upsert_profile`), la serialización utiliza `json.dumps({"name": display_name or ""})` garantizando el escape de comillas y caracteres de control, en lugar de interpolación cruda en f-strings.
3. **Validación Criptográfica de Tokens JWT:**
   - *Amenaza:* Falsificación de tokens mediante firmas débiles o secretos conocidos.
   - *Prevención:* En modo local se exige una clave simétrica `JWT_SECRET_KEY` de alta entropía (mínimo 32 caracteres). El algoritmo está fijado a `HS256`. Los tokens de refresco son diferenciados por el reclamo `type="refresh"` para evitar que un token de acceso sea utilizado como token de refresco o viceversa.
