# Requisitos: Núcleo de Identidad y Acceso

## Requisitos

### Requisito 1: Asistente de Configuración Inicial (Setup Wizard)
**Objetivo:** Como administrador principal, quiero que el sistema detecte la primera ejecución y me guíe para crear la cuenta de administrador inicial, para establecer la base segura del sistema antes de cualquier operación.

#### Criterios de Aceptación
1. When el sistema se ejecuta por primera vez y la base de datos no contiene ningún usuario registrado, the system shall activar el asistente de configuración inicial como prerrequisito obligatorio antes de permitir cualquier otra operación en la plataforma.
2. When el asistente de configuración inicial está activo, the system shall guiar la creación de la cuenta del administrador principal solicitando credenciales de usuario y contraseña.
3. If la base de datos ya contiene al menos un usuario registrado, the system shall omitir el asistente de configuración inicial y dirigir al flujo de autenticación estándar.
4. When la cuenta del administrador principal es creada exitosamente a través del asistente, the system shall asignarle automáticamente el rol de administrador con todos sus permisos asociados.
5. The system shall impedir que el asistente de configuración inicial pueda ser omitido o saltado mientras no exista al menos un usuario administrador registrado.

### Requisito 2: Autenticación de Usuarios
**Objetivo:** Como usuario (administrador, cajero o bodeguero), quiero iniciar sesión con mis credenciales propias de usuario y contraseña, para que cada acción o transacción que ejecute quede asociada a mi responsable.

#### Criterios de Aceptación
1. When un usuario proporciona un nombre de usuario y contraseña válidos que coinciden con una cuenta activa registrada, the system shall autenticar al usuario y establecer una sesión asociada a su identidad.
2. If un usuario proporciona credenciales inválidas (usuario inexistente o contraseña incorrecta), the system shall denegar el acceso y registrar el intento fallido.
3. If la cuenta del usuario se encuentra desactivada, the system shall denegar el acceso a la autenticación independientemente de la validez de las credenciales.
4. When un usuario se autentica exitosamente, the system shall asociar todas las acciones y transacciones posteriores de su sesión a su identidad de usuario.
5. The system shall requerir autenticación válida como prerrequisito para acceder a cualquier funcionalidad operativa de la plataforma.

### Requisito 3: Gestión de Usuarios
**Objetivo:** Como administrador, quiero crear, editar, activar/desactivar y eliminar cuentas de usuario para cajeros y bodegueros, para controlar quién tiene acceso al sistema y con qué rol.

#### Criterios de Aceptación
1. When un administrador crea una nueva cuenta de usuario, the system shall registrar las credenciales del usuario y asignarle un rol operativo (administrador, cajero o bodeguero).
2. When un administrador edita una cuenta de usuario existente, the system shall actualizar los datos de la cuenta y aplicar los cambios de rol o credenciales de forma inmediata en las validaciones de acceso posteriores.
3. When un administrador desactiva una cuenta de usuario, the system shall impedir que dicho usuario pueda autenticarse en el sistema.
4. When un administrador activa una cuenta de usuario previamente desactivada, the system shall restablecer la capacidad de autenticación de dicho usuario conforme a las políticas de seguridad vigentes.
5. When un administrador elimina una cuenta de usuario, the system shall remover la capacidad de acceso de dicho usuario y conservar la trazabilidad de las acciones y transacciones históricas asociadas a su identidad.
6. If un usuario sin rol de administrador intenta ejecutar operaciones de gestión de usuarios, the system shall denegar dicha operación por falta de permisos.

### Requisito 4: Gestión de Roles y Permisos Granulares
**Objetivo:** Como administrador, quiero definir y asignar los tres roles operativos (administrador, cajero, bodeguero) con permisos granulares específicos, para proteger la integridad de precios, inventario y reportes financieros.

#### Criterios de Aceptación
1. The system shall definir tres roles operativos: administrador, cajero y bodeguero, cada uno con un conjunto de permisos asociados que determinan las funciones a las que puede acceder.
2. When un usuario autenticado intenta ejecutar una acción sensible, the system shall validar que su rol posea el permiso granular correspondiente antes de permitir la operación.
3. If un usuario autenticado no posee el permiso granular requerido para una acción sensible, the system shall denegar la operación y no ejecutar ningún cambio en los datos.
4. When un usuario con rol de cajero intenta modificar precios o eliminar registros, the system shall denegar la operación por carecer del permiso correspondiente.
5. When un usuario con rol de bodeguero intenta modificar precios o acceder a reportes financieros sensibles, the system shall denegar la operación por carecer del permiso correspondiente.
6. When un usuario con rol de administrador ejecuta acciones de modificación de precios, eliminación de registros o acceso a reportes financieros, the system shall permitir la operación conforme a los permisos granulares asignados al rol administrador.
7. The system shall garantizar que las acciones sensibles de modificación de precios, eliminación de registros y acceso a reportes financieros queden restringidas exclusivamente a los roles que posean el permiso granular correspondiente.

### Requisito 5: Políticas de Seguridad Configurables
**Objetivo:** Como administrador, quiero configurar políticas de seguridad de longitud/complejidad de contraseña y bloqueo de cuenta por intentos fallidos, para cumplir con las regulaciones locales de protección de datos.

#### Criterios de Aceptación
1. When un administrador configura los requisitos de longitud y complejidad de contraseña, the system shall aplicar dichos requisitos a la creación y modificación de contraseñas de todas las cuentas de usuario.
2. When un usuario crea o modifica una contraseña, the system shall validar que cumpla con la longitud mínima y los requisitos de complejidad configurados por el administrador.
3. If una contraseña no cumple con los requisitos de longitud o complejidad configurados, the system shall rechazar la contraseña y no permitir su registro.
4. When un administrador configura el umbral de intentos fallidos de autenticación, the system shall bloquear la cuenta de un usuario al alcanzar dicho número de intentos fallidos consecutivos.
5. When una cuenta es bloqueada por exceder el umbral de intentos fallidos, the system shall impedir que el usuario se autentique con dicha cuenta.
6. When una cuenta se encuentra bloqueada por intentos fallidos, the system shall permitir que el administrador la desbloquee o restablezca sus credenciales mediante la gestión interna de usuarios.
7. The system shall aplicar las políticas de seguridad configuradas de forma uniforme a todos los roles de usuario del sistema.

### Requisito 6: Personalización por Rol
**Objetivo:** Como usuario autenticado, quiero que el sistema adapte las funcionalidades visibles y accesibles según mi rol, para que solo interactúe con las operaciones que me corresponden.

#### Criterios de Aceptación
1. When un usuario se autentica exitosamente, the system shall determinar su rol y presentar únicamente las funcionalidades y operaciones para las cuales su rol posee permisos.
2. When un usuario con rol de cajero accede al sistema, the system shall presentar las funcionalidades del Punto de Venta (POS) sin exponer opciones de modificación de precios ni eliminación de registros.
3. When un usuario con rol de bodeguero accede al sistema, the system shall presentar las funcionalidades de gestión de inventario y recepción de mercancía sin exponer opciones de modificación de precios ni acceso a reportes financieros sensibles.
4. When un usuario con rol de administrador accede al sistema, the system shall presentar las funcionalidades de gestión de usuarios, roles, permisos, políticas de seguridad y las funciones sensibles protegidas.
5. If un usuario intenta acceder a una funcionalidad no contemplada en la personalización de su rol, the system shall denegar el acceso a dicha funcionalidad.

### Requisito 7: Trazabilidad de Sesión
**Objetivo:** Como sistema, quiero asociar cada acción o transacción ejecutada al usuario responsable que la realizó, para garantizar que toda operación sensible quede trazada a un responsable identificable.

#### Criterios de Aceptación
1. When un usuario autenticado ejecuta una acción sensible o una transacción en el sistema, the system shall registrar dicha acción asociada a la identidad del usuario que la ejecutó.
2. When una acción sensible o transacción es ejecutada, the system shall conservar el registro de trazabilidad que identifique al usuario responsable, de forma que pueda ser consultado posteriormente.
3. If una acción sensible o transacción no puede ser asociada a un usuario autenticado, the system shall denegar su ejecución.
4. The system shall mantener la trazabilidad de las acciones sensibles y transacciones asociadas a cada usuario incluso si la cuenta de dicho usuario es posteriormente desactivada o eliminada.
5. The system shall registrar la trazabilidad de acciones sensibles y transacciones sin requerir un log exhaustivo de toda lectura de datos.
