# Tareas: Núcleo de Identidad y Acceso

## Fase / Sprint 1: Configuración del Proyecto y Fundación Backend

- [ ] **T-01 Configurar el proyecto backend FastAPI con estructura base** (Cubre Req 1, Req 2)
  - [ ] Crear el archivo `src/backend/pyproject.toml` con las dependencias de FastAPI, SQLAlchemy, Pydantic, PyJWT, passlib y uvicorn, verificando que el archivo se genere correctamente.
  - [ ] Ejecutar `uv lock` en `src/backend/` para generar el archivo `uv.lock`, verificando que se resuelvan todas las dependencias sin errores.
  - [ ] Crear los paquetes Python `backend/__init__.py`, `backend/core/__init__.py` y `backend/identity_access/__init__.py` como archivos vacíos, verificando su existencia en el árbol de directorios.
  - [ ] Implementar `src/backend/backend/database.py` con la configuración de SQLAlchemy (engine, SessionLocal, Base declarativa) apuntando a `src/backend/app.db`, verificando que la sesión de base de datos se inicialice correctamente.
  - [ ] Implementar `src/backend/backend/main.py` con la instancia FastAPI y el registro de routers de `identity_access`, verificando que la aplicación arranque con `uvicorn` sin errores de importación.

- [ ] **T-02 Configurar el proyecto frontend React + Vite + Tailwind** (Cubre Req 6)
  - [ ] Crear los archivos de configuración `src/frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `tailwind.config.js`, `postcss.config.js` e `index.html`, verificando que `npm install` se ejecute sin errores.
  - [ ] Crear los archivos base `src/frontend/src/main.tsx`, `App.tsx` e `index.css` con la configuración de Tailwind, verificando que la aplicación renderice un componente vacío en el navegador.
  - [ ] Implementar `src/frontend/src/api/client.ts` con una instancia de fetch/axios configurada con la URL base del backend y manejo de errores HTTP, verificando que las peticiones se envíen correctamente.

## Fase / Sprint 2: Modelos de Datos y Esquemas

- [ ] **T-03 Implementar modelos ORM de entidades de identidad y acceso** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 7)
  - [ ] Implementar en `src/backend/backend/identity_access/models.py` la entidad `User` con atributos `id`, `username` (unique), `password_hash`, `full_name`, `role_id` (FK a Role), `is_active`, `is_locked`, `failed_attempts`, `created_at` y `updated_at`, verificando que el modelo se registre en la metadata de SQLAlchemy.
  - [ ] Implementar en el mismo archivo la entidad `Role` con atributos `id`, `name` (unique), `description` y relación N:M con `Permission`, verificando que la tabla de asociación role_permission se genere correctamente.
  - [ ] Implementar la entidad `Permission` con atributos `id`, `code` (unique) y `description`, verificando que los permisos granulares puedan ser referenciados por código.
  - [ ] Implementar la entidad `SecurityPolicy` con atributos `id`, `min_password_length` (default 8), `require_uppercase` (default True), `require_lowercase` (default True), `require_digit` (default True), `require_special_char` (default False), `max_failed_attempts` (default 5) y `updated_at`, verificando que se cree la tabla en la base de datos.
  - [ ] Implementar la entidad `SessionTrace` con atributos `id`, `user_id` (FK a User), `username`, `action`, `entity_type`, `entity_id` (opcional) y `timestamp`, verificando que se cree la tabla en la base de datos.
  - [ ] Crear la función de inicialización de tablas que ejecute `Base.metadata.create_all()` al arrancar la aplicación, verificando que las tablas `users`, `roles`, `permissions`, `role_permissions`, `security_policies` y `session_traces` existan en `app.db`.

- [ ] **T-04 Implementar esquemas Pydantic de entrada/salida** (Cubre Req 2, Req 3, Req 5)
  - [ ] Implementar en `src/backend/backend/identity_access/schemas.py` los esquemas `UserCreate` (username, password, full_name, role_id), `UserUpdate` (full_name, role_id, password opcionales) y `UserOut` (id, username, full_name, role_id, role_name, is_active, is_locked, permissions), verificando que los modelos se validen correctamente con Pydantic.
  - [ ] Implementar el esquema `LoginRequest` con campos `username` y `password`, verificando su serialización correcta.
  - [ ] Implementar el esquema `SecurityPolicyUpdate` con campos `min_password_length`, `require_uppercase`, `require_lowercase`, `require_digit`, `require_special_char` y `max_failed_attempts`, verificando su serialización correcta.
  - [ ] Implementar los esquemas de salida para `Role`, `Permission`, `SecurityPolicy` y `SessionTrace` necesarios para las respuestas de la API, verificando que todos los campos requeridos estén presentes.

## Fase / Sprint 3: Seguridad Core y Dependencias

- [ ] **T-05 Implementar utilidades de seguridad (hashing y JWT)** (Cubre Req 2, Req 5)
  - [ ] Implementar en `src/backend/backend/core/security.py` la función de hash de contraseñas usando passlib/bcrypt con `hash_password()` y `verify_password()`, verificando que el hash generado sea verificable.
  - [ ] Implementar las funciones de creación y decodificación de tokens JWT (`create_access_token()` y `decode_token()`) con expiración configurable, verificando que un token generado pueda ser decodificado correctamente.
  - [ ] Implementar la constante de configuración de secreto JWT y algoritmo en el mismo archivo, verificando que esté disponible para los servicios.

- [ ] **T-06 Implementar dependencias de autenticación y autorización** (Cubre Req 2, Req 4, Req 6)
  - [ ] Implementar en `src/backend/backend/core/deps.py` la dependencia `get_current_user` que extraiga y valide el token JWT del header Authorization, verificando que retorne el objeto `User` autenticado.
  - [ ] Implementar la dependencia `require_permission(permission_code)` como factory que valide que el usuario autenticado posea el permiso granular requerido, verificando que retorne 403 cuando el permiso no existe.
  - [ ] Implementar la dependencia `require_admin` que valide que el usuario autenticado tenga rol de administrador, verificando que deniegue el acceso a usuarios no administradores.

## Fase / Sprint 4: Servicios de Negocio

- [ ] **T-07 Implementar SetupWizardService** (Cubre Req 1)
  - [ ] Implementar en `src/backend/backend/identity_access/services.py` el método `SetupWizardService.needs_setup()` que consulte si existe al menos un usuario en la tabla `users`, retornando `True` si la tabla está vacía, verificando el comportamiento con una base de datos vacía y una poblada.
  - [ ] Implementar el método `SetupWizardService.create_initial_admin(username, password, full_name)` que cree el primer usuario con rol administrador, valide la contraseña contra la política de seguridad vigente y retorne `UserOut`, verificando que el usuario se persista con `is_active=True` y rol administrador.
  - [ ] Implementar la lógica de seed de roles y permisos base (administrador, cajero, bodeguero con sus permisos granulares) que se ejecute al inicializar la base de datos, verificando que los tres roles y sus permisos asociados existan tras la inicialización.

- [ ] **T-08 Implementar AuthService** (Cubre Req 2, Req 5)
  - [ ] Implementar el método `AuthService.validate_credentials(username, password)` que busque el usuario por username, verifique que esté activo y no bloqueado, y valide la contraseña con `verify_password()`, retornando el objeto `User` o lanzando excepción, verificando los casos de usuario inexistente, contraseña incorrecta, cuenta desactivada y cuenta bloqueada.
  - [ ] Implementar el método `AuthService.register_failed_attempt(user)` que incremente `failed_attempts` del usuario y persista el cambio, verificando que el contador se actualice en la base de datos.
  - [ ] Implementar el método `AuthService.lock_account_if_threshold_reached(user)` que compare `failed_attempts` contra `max_failed_attempts` de la política vigente y establezca `is_locked=True` si se alcanza el umbral, verificando el bloqueo al alcanzar el umbral configurado.
  - [ ] Implementar el método `AuthService.reset_failed_attempts(user)` que reinicie `failed_attempts` a 0 tras una autenticación exitosa, verificando que el contador se reinicie.
  - [ ] Implementar el método `AuthService.create_session(user)` que genere un token JWT con la identidad del usuario y sus permisos, retornando el token, verificando que el token contenga los claims esperados.
  - [ ] Implementar el método `AuthService.authenticate(username, password)` que orqueste la validación de credenciales, el registro de intentos fallidos, el bloqueo por umbral y la creación de sesión, retornando `UserOut` con token, verificando el flujo completo de autenticación exitosa y fallida.

- [ ] **T-09 Implementar UserService** (Cubre Req 3, Req 5)
  - [ ] Implementar el método `UserService.create_user(data: UserCreate)` que valide la contraseña contra la política de seguridad, hashee la contraseña, cree el usuario con el rol asignado y registre la trazabilidad, retornando `UserOut`, verificando que el usuario se cree correctamente y que una contraseña débil sea rechazada.
  - [ ] Implementar el método `UserService.update_user(user_id, data: UserUpdate)` que actualice `full_name`, `role_id` y/o `password` (validando política si se cambia contraseña), retornando `UserOut`, verificando que los cambios se reflejen inmediatamente.
  - [ ] Implementar el método `UserService.deactivate_user(user_id)` que establezca `is_active=False`, retornando `UserOut`, verificando que el usuario desactivado no pueda autenticarse.
  - [ ] Implementar el método `UserService.activate_user(user_id)` que establezca `is_active=True`, retornando `UserOut`, verificando que el usuario reactivado pueda autenticarse.
  - [ ] Implementar el método `UserService.delete_user(user_id)` que elimine el registro de usuario de la tabla `users` conservando los `SessionTrace` asociados, verificando que el usuario no pueda acceder pero sus trazas persistan.
  - [ ] Implementar el método `UserService.unlock_user(user_id)` que establezca `is_locked=False` y `failed_attempts=0`, retornando `UserOut`, verificando que el usuario desbloqueado pueda autenticarse.
  - [ ] Implementar el método `UserService.reset_password(user_id, new_password)` que valide la nueva contraseña contra la política y la actualice, verificando que la nueva contraseña funcione para autenticación.
  - [ ] Implementar el método `UserService.list_users()` que retorne la lista de todos los usuarios con sus roles y permisos como `UserOut`, verificando que la respuesta incluya todos los campos esperados.

- [ ] **T-10 Implementar RoleService** (Cubre Req 4)
  - [ ] Implementar el método `RoleService.list_roles()` que retorne todos los roles con sus permisos asociados, verificando que los tres roles base (administrador, cajero, bodeguero) estén presentes.
  - [ ] Implementar el método `RoleService.get_role_permissions(role_id)` que retorne la lista de permisos del rol especificado, verificando que retorne los permisos correctos para cada rol.
  - [ ] Implementar el método `RoleService.has_permission(user, permission_code)` que verifique si el rol del usuario posee el permiso granular indicado, retornando booleano, verificando que el administrador tenga todos los permisos y que cajero/bodeguero no tengan permisos de modificación de precios.
  - [ ] Implementar el método `RoleService.assign_permission(role_id, permission_code)` que asocie un permiso a un rol, verificando que la relación se persista en la tabla de asociación.
  - [ ] Implementar el método `RoleService.remove_permission(role_id, permission_code)` que elimine la asociación permiso-rol, verificando que el permiso ya no esté disponible para ese rol.

- [ ] **T-11 Implementar SecurityPolicyService** (Cubre Req 5)
  - [ ] Implementar el método `SecurityPolicyService.get_policy()` que retorne la política de seguridad vigente (creando una con valores por defecto si no existe), verificando que se retorne la política con valores por defecto en primera ejecución.
  - [ ] Implementar el método `SecurityPolicyService.update_policy(data: SecurityPolicyUpdate)` que actualice los parámetros de la política y persista los cambios, retornando la política actualizada, verificando que los nuevos valores se apliquen.
  - [ ] Implementar el método `SecurityPolicyService.validate_password(password)` que valide la contraseña contra la política vigente (longitud mínima, mayúsculas, minúsculas, dígitos, caracteres especiales), retornando booleano, verificando que una contraseña que cumpla todos los requisitos retorne `True` y una que no los cumpla retorne `False`.
  - [ ] Implementar el método `SecurityPolicyService.get_failed_attempt_threshold()` que retorne el valor de `max_failed_attempts` de la política vigente, verificando que retorne el valor configurado.

- [ ] **T-12 Implementar TraceService** (Cubre Req 7)
  - [ ] Implementar el método `TraceService.record_action(user, action, entity_type, entity_id)` que cree un registro `SessionTrace` con la identidad del usuario y la acción ejecutada, verificando que el registro se persista con `user_id`, `username`, `action`, `entity_type`, `entity_id` y `timestamp`.
  - [ ] Implementar el método `TraceService.list_traces(user_id)` que retorne la lista de trazas de un usuario específico, verificando que retorne los registros históricos incluso si el usuario fue eliminado o desactivado.

## Fase / Sprint 5: Routers de API Backend

- [ ] **T-13 Implementar SetupRouter** (Cubre Req 1)
  - [ ] Implementar en `src/backend/backend/identity_access/routes.py` el endpoint `GET /setup/status` que retorne `{needs_setup: bool}` consultando `SetupWizardService.needs_setup()`, verificando que retorne `True` con base de datos vacía y `False` con al menos un usuario.
  - [ ] Implementar el endpoint `POST /setup/initialize` que reciba username, password y full_name, cree el administrador inicial y retorne `UserOut`, verificando que el primer usuario creado tenga rol administrador con todos los permisos.

- [ ] **T-14 Implementar AuthRouter** (Cubre Req 2)
  - [ ] Implementar el endpoint `POST /auth/login` que reciba `LoginRequest`, llame a `AuthService.authenticate()` y retorne el token de sesión con datos del usuario, verificando que retorne 200 con credenciales válidas y 401 con credenciales inválidas o cuenta bloqueada/desactivada.
  - [ ] Implementar el endpoint `POST /auth/logout` que invalide la sesión actual del usuario autenticado, verificando que el token deje de ser válido.
  - [ ] Implementar el endpoint `GET /auth/me` que retorne los datos del usuario autenticado actual (incluyendo rol y permisos), verificando que retorne 401 sin token válido y 200 con token válido.

- [ ] **T-15 Implementar UserRouter** (Cubre Req 3, Req 5)
  - [ ] Implementar el endpoint `GET /users` protegido con `require_admin` que retorne la lista de usuarios, verificando que un usuario no administrador reciba 403.
  - [ ] Implementar el endpoint `POST /users` protegido con `require_admin` que cree un nuevo usuario, verificando que se valide la política de contraseña y se asigne el rol correctamente.
  - [ ] Implementar el endpoint `PUT /users/{user_id}` protegido con `require_admin` que actualice los datos de un usuario, verificando que los cambios se apliquen inmediatamente.
  - [ ] Implementar el endpoint `DELETE /users/{user_id}` protegido con `require_admin` que elimine un usuario conservando sus trazas, verificando que las `SessionTrace` del usuario persistan tras la eliminación.
  - [ ] Implementar los endpoints `POST /users/{user_id}/activate` y `POST /users/{user_id}/deactivate` protegidos con `require_admin`, verificando que el estado de activación se actualice correctamente.
  - [ ] Implementar el endpoint `POST /users/{user_id}/unlock` protegido con `require_admin` que desbloquee una cuenta bloqueada, verificando que el usuario pueda autenticarse tras el desbloqueo.
  - [ ] Implementar el endpoint `POST /users/{user_id}/reset-password` protegido con `require_admin` que restablezca la contraseña de un usuario validando la política de seguridad, verificando que la nueva contraseña sea funcional.

- [ ] **T-16 Implementar RoleRouter** (Cubre Req 4)
  - [ ] Implementar el endpoint `GET /roles` protegido con `require_admin` que retorne la lista de roles con sus permisos, verificando que los tres roles base estén presentes.
  - [ ] Implementar el endpoint `GET /roles/{role_id}/permissions` protegido con `require_admin` que retorne los permisos de un rol específico, verificando la respuesta correcta para cada rol.
  - [ ] Implementar el endpoint `POST /roles/{role_id}/permissions` protegido con `require_admin` que asigne un permiso a un rol, verificando que la asignación se persista.
  - [ ] Implementar el endpoint `DELETE /roles/{role_id}/permissions/{permission_code}` protegido con `require_admin` que elimine un permiso de un rol, verificando que el permiso ya no esté disponible.

- [ ] **T-17 Implementar SecurityPolicyRouter** (Cubre Req 5)
  - [ ] Implementar el endpoint `GET /security-policy` protegido con `require_admin` que retorne la política de seguridad vigente, verificando que retorne los valores por defecto en primera ejecución.
  - [ ] Implementar el endpoint `PUT /security-policy` protegido con `require_admin` que actualice la política de seguridad, verificando que los nuevos valores se apliquen a las validaciones posteriores de contraseña y bloqueo.

- [ ] **T-18 Implementar TraceRouter** (Cubre Req 7)
  - [ ] Implementar el endpoint `GET /traces` protegido con `require_admin` que retorne todas las trazas de acciones sensibles registradas, verificando que se retorne la lista completa de registros.
  - [ ] Implementar el endpoint `GET /traces/user/{user_id}` protegido con `require_admin` que retorne las trazas de un usuario específico, verificando que retorne registros históricos incluso si el usuario fue eliminado.

## Fase / Sprint 6: Frontend - Contexto de Autenticación y Protección de Rutas

- [ ] **T-19 Implementar API de autenticación en frontend** (Cubre Req 2)
  - [ ] Implementar en `src/frontend/src/api/auth.ts` las funciones `login()`, `logout()`, `getMe()` y `getSetupStatus()` que consuman los endpoints del backend, verificando que las llamadas se realicen correctamente con el token en el header.
  - [ ] Implementar la gestión del token JWT en `localStorage` con funciones de guardado, lectura y eliminación, verificando que el token persista entre recargas de página.

- [ ] **T-20 Implementar AuthContext** (Cubre Req 2, Req 6)
  - [ ] Implementar en `src/frontend/src/context/AuthContext.tsx` el contexto `AuthContext` que exponga `user`, `login()`, `logout()`, `isAuthenticated` y `isLoading`, verificando que el estado se actualice correctamente tras login/logout.
  - [ ] Implementar la lógica de inicialización que al montar la aplicación consulte `GET /auth/me` con el token almacenado para restaurar la sesión, verificando que el usuario autenticado se cargue al recargar la página.
  - [ ] Implementar la lógica de verificación de estado de setup que consulte `GET /setup/status` al iniciar la aplicación, verificando que se determine correctamente si se requiere el asistente de configuración.

- [ ] **T-21 Implementar componentes de protección de rutas** (Cubre Req 6)
  - [ ] Implementar en `src/frontend/src/components/ProtectedRoute.tsx` el componente que redirija a la página de login si el usuario no está autenticado, verificando que las rutas protegidas no sean accesibles sin sesión.
  - [ ] Implementar en `src/frontend/src/components/RoleGate.tsx` el componente que condicionalmente renderice su contenido solo si el usuario posee el permiso o rol requerido, verificando que el contenido se oculte para usuarios sin el permiso.

## Fase / Sprint 7: Frontend - Páginas

- [ ] **T-22 Implementar SetupWizardPage** (Cubre Req 1)
  - [ ] Implementar en `src/frontend/src/pages/SetupWizardPage.tsx` el formulario guiado de creación del administrador principal con campos de username, full_name, password y confirmación de password, verificando que el formulario valide que las contraseñas coincidan.
  - [ ] Implementar la llamada a `POST /setup/initialize` al enviar el formulario y la redirección al login tras la creación exitosa, verificando que el flujo completo funcione de extremo a extremo.
  - [ ] Implementar la validación de requisitos de contraseña en el frontend (longitud mínima, mayúsculas, minúsculas, dígitos) mostrando mensajes de error claros, verificando que se muestren los errores antes de enviar al backend.

- [ ] **T-23 Implementar LoginPage** (Cubre Req 2)
  - [ ] Implementar en `src/frontend/src/pages/LoginPage.tsx` el formulario de inicio de sesión con campos de username y password, verificando que el formulario se renderice correctamente.
  - [ ] Implementar la llamada a `POST /auth/login` al enviar el formulario y la redirección al dashboard tras autenticación exitosa, verificando que el flujo de login funcione correctamente.
  - [ ] Implementar el manejo de errores de autenticación mostrando mensajes claros (credenciales inválidas, cuenta bloqueada, cuenta desactivada), verificando que los mensajes de error se muestren al usuario.

- [ ] **T-24 Implementar DashboardPage** (Cubre Req 6)
  - [ ] Implementar en `src/frontend/src/pages/DashboardPage.tsx` la página principal que muestre el nombre del usuario autenticado y su rol, verificando que la información del usuario se muestre correctamente.
  - [ ] Implementar la personalización por rol del menú de navegación: el administrador ve enlaces a gestión de usuarios, roles, políticas de seguridad y funciones sensibles; el cajero ve solo enlaces al POS; el bodeguero ve solo enlaces a inventario y recepción, verificando que cada rol vea únicamente sus opciones correspondientes.
  - [ ] Implementar el botón de logout que llame a `POST /auth/logout` y redirija al login, verificando que la sesión se cierre correctamente.

- [ ] **T-25 Implementar UsersPage** (Cubre Req 3, Req 5)
  - [ ] Implementar en `src/frontend/src/pages/UsersPage.tsx` la tabla de usuarios que consuma `GET /users` mostrando username, full_name, rol, estado (activo/bloqueado) y acciones, verificando que la lista se cargue correctamente.
  - [ ] Implementar el formulario modal de creación de usuario con campos username, full_name, password y selección de rol, consumiendo `POST /users`, verificando que un nuevo usuario se cree correctamente.
  - [ ] Implementar el formulario modal de edición de usuario con campos full_name, rol y opción de cambiar contraseña, consumiendo `PUT /users/{user_id}`, verificando que los cambios se apliquen.
  - [ ] Implementar los botones de activar/desactivar, desbloquear y eliminar usuario con confirmación, consumiendo los endpoints correspondientes, verificando que cada acción actualice el estado del usuario en la tabla.
  - [ ] Implementar el botón de restablecer contraseña que abra un modal para ingresar la nueva contraseña, consumiendo `POST /users/{user_id}/reset-password`, verificando que la contraseña se actualice correctamente.

- [ ] **T-26 Implementar RolesPage** (Cubre Req 4)
  - [ ] Implementar en `src/frontend/src/pages/RolesPage.tsx` la vista de roles que consuma `GET /roles` mostrando los tres roles con sus descripciones, verificando que los roles se carguen correctamente.
  - [ ] Implementar la vista de permisos por rol que consuma `GET /roles/{role_id}/permissions` mostrando los permisos granulares asignados, verificando que los permisos se muestren correctamente para cada rol.
  - [ ] Implementar la funcionalidad de asignar/remover permisos a roles mediante checkboxes o botones, consumiendo `POST /roles/{role_id}/permissions` y `DELETE /roles/{role_id}/permissions/{permission_code}`, verificando que los cambios de permisos se reflejen en la interfaz.

- [ ] **T-27 Implementar SecurityPolicyPage** (Cubre Req 5)
  - [ ] Implementar en `src/frontend/src/pages/SecurityPolicyPage.tsx` el formulario de configuración de política de seguridad con campos para longitud mínima de contraseña, requisitos de mayúsculas/minúsculas/dígitos/caracteres especiales y umbral de intentos fallidos, verificando que el formulario se cargue con los valores actuales de la política.
  - [ ] Implementar la llamada a `PUT /security-policy` al guardar los cambios, verificando que la política actualizada se persista y se muestre un mensaje de confirmación.

## Fase / Sprint 8: Integración y Pruebas de Extremo a Extremo

- [ ] **T-28 Integrar rutas y configuración de App.tsx** (Cubre Req 1, Req 2, Req 6)
  - [ ] Configurar en `src/frontend/src/App.tsx` el enrutamiento con React Router incluyendo rutas para SetupWizard, Login, Dashboard, Users, Roles y SecurityPolicy, verificando que todas las rutas estén registradas.
  - [ ] Implementar la lógica de redirección condicional: si `needs_setup` es `True`, redirigir a SetupWizardPage; si no hay sesión, redirigir a LoginPage; si hay sesión, redirigir al Dashboard, verificando que el flujo de navegación inicial sea correcto.
  - [ ] Envolver las rutas protegidas con `ProtectedRoute` y las secciones sensibles con `RoleGate`, verificando que el acceso no autorizado sea bloqueado en el frontend.

- [ ] **T-29 Pruebas de integración de extremo a extremo** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7)
  - [ ] Ejecutar el flujo completo de Setup Wizard: iniciar con base de datos vacía, verificar que `GET /setup/status` retorne `needs_setup=True`, crear el administrador inicial y verificar que el usuario se cree con rol administrador y todos los permisos.
  - [ ] Ejecutar el flujo de autenticación: iniciar sesión con el administrador creado, verificar que se reciba un token JWT válido y que `GET /auth/me` retorne los datos correctos del usuario.
  - [ ] Ejecutar el flujo de gestión de usuarios: crear un usuario cajero y un usuario bodeguero, verificar que puedan iniciar sesión con sus credenciales y que sus roles limiten sus permisos.
  - [ ] Ejecutar el flujo de permisos granulares: verificar que un cajero no pueda modificar precios ni eliminar registros, que un bodeguero no pueda modificar precios ni acceder a reportes financieros, y que el administrador sí pueda ejecutar todas las acciones sensibles.
  - [ ] Ejecutar el flujo de políticas de seguridad: configurar una política con requisitos estrictos, verificar que una contraseña débil sea rechazada al crear un usuario, y que una contraseña que cumpla los requisitos sea aceptada.
  - [ ] Ejecutar el flujo de bloqueo por intentos fallidos: configurar el umbral en 3, intentar autenticarse 3 veces con contraseña incorrecta y verificar que la cuenta quede bloqueada y no pueda autenticarse.
  - [ ] Ejecutar el flujo de trazabilidad: verificar que al ejecutar acciones sensibles (crear usuario, modificar política, etc.) se registren trazas en `SessionTrace` asociadas al usuario autenticado.
  - [ ] Ejecutar el flujo de personalización por rol: verificar que al iniciar sesión como cajero solo se muestren opciones del POS, como bodeguero solo opciones de inventario, y como administrador todas las opciones de gestión.
