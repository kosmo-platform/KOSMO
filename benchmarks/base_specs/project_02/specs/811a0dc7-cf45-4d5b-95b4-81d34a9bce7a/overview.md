# Overview: Núcleo de Identidad y Acceso

## 1. Problema y Objetivo

**Problema:** Los supermercados pequeños y medianos operan con sistemas fragmentados donde el acceso a funciones sensibles (modificación de precios, eliminación de registros, consulta de reportes financieros) no está controlado ni trazado por usuario. Cualquier empleado con acceso a la caja o al inventario puede alterar datos críticos sin dejar rastro del responsable, lo que facilita errores operativos, pérdidas por merma no atribuibles y riesgo de incumplimiento de regulaciones de protección de datos. Sin una capa de identidad y control de acceso, no existe forma de garantizar que solo el personal autorizado realice acciones que comprometan la integridad de precios, inventario y reportes financieros.

**Objetivo:** Establecer la base segura y fundacional del sistema gestionando la autenticación, autorización y personalización por rol (administrador, cajero, bodeguero). Definir permisos granulares que protejan la integridad de precios, inventario y reportes financieros, garantizando que cada acción sensible quede asociada a un responsable identificable. Incluye un asistente de configuración inicial (Setup Wizard) para el primer uso y políticas de seguridad configurables que permitan cumplir con las regulaciones locales de protección de datos. Este módulo es prerrequisito para toda operación en la plataforma.

## 2. Usuarios Involucrados

- **Administrador/Gerente**: Es el responsable de crear cuentas para cajeros y bodegueros, asignando roles específicos que limitan su acceso a funciones sensibles. Configura las políticas de seguridad (longitud de contraseña, bloqueo por intentos fallidos) para cumplir con regulaciones de protección de datos. Es el primer usuario creado a través del asistente de configuración inicial.
- **Cajero**: Inicia sesión en el Punto de Venta (POS) con credenciales propias para que cada transacción quede asociada a su responsable. Su rol limita su acceso a funciones sensibles como modificación de precios o eliminación de registros.
- **Bodeguero**: Requiere autenticación y un rol que le permita gestionar inventario y recepción de mercancía, pero sin acceso a modificación de precios ni a reportes financieros sensibles.

## 3. Alcance (Scope)

### Dentro del Alcance (In)
- **Asistente de Configuración Inicial (Setup Wizard):** Detección de primera ejecución (base de datos sin usuarios) y flujo guiado para crear la cuenta del administrador principal.
- **Autenticación de usuarios:** Inicio de sesión con credenciales propias (usuario y contraseña) para todos los roles.
- **Gestión de usuarios:** Creación, edición, activación/desactivación y eliminación de cuentas de usuario por parte del administrador.
- **Gestión de roles:** Definición de los tres roles operativos (administrador, cajero, bodeguero) con sus permisos asociados.
- **Permisos granulares:** Asignación y validación de permisos específicos que protejan funciones sensibles como modificación de precios, eliminación de registros y acceso a reportes financieros.
- **Políticas de seguridad configurables:** Configuración de requisitos de longitud/complejidad de contraseña y bloqueo de cuenta por intentos fallidos.
- **Personalización por rol:** Adaptación de la interfaz y las funcionalidades visibles según el rol del usuario autenticado.
- **Trazabilidad de sesión:** Asociación de cada acción o transacción del sistema al usuario responsable que la ejecutó.

### Fuera del Alcance (Out)
- **Gestión de recursos humanos avanzada:** Nómina, asistencia, evaluación de desempeño u otras funcionalidades de RRHH. Solo se gestionan roles y permisos operativos.
- **Autenticación multifactor (MFA) o integración con proveedores de identidad externos (SSO, LDAP, Active Directory):** Se implementará en fases posteriores si el negocio lo requiere.
- **Recuperación de contraseña por canales externos (correo electrónico, SMS):** La gestión de credenciales se limita al restablecimiento interno por parte del administrador.
- **Gestión de clientes frecuentes o programa de lealtad:** No forma parte de la identidad de usuarios internos del sistema.
- **Auditoría avanzada de datos (logs de acceso a nivel de registro de datos):** Solo se registra la trazabilidad de acciones sensibles y transacciones, no un log exhaustivo de toda lectura de datos.
- **Facturación electrónica con validación fiscal en tiempo real:** Se implementará en una fase posterior y no depende de este módulo.

## 4. Dependencias y Restricciones

- **Upstream:** Ninguna. Este es un módulo fundacional.
