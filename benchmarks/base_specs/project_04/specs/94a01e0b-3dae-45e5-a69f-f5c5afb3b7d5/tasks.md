# Tareas: Gestión de Pacientes y Expediente Clínico Electrónico (HCE)

## Fase / Sprint 1: Configuración del Proyecto y Fundación Backend

- [ ] **T-01 Configuración del Proyecto Backend (FastAPI + SQLAlchemy)** (Cubre Req 1, Req 2, Req 10)
  - [ ] Crear el archivo `src/backend/pyproject.toml` con las dependencias de FastAPI, SQLAlchemy, Pydantic, uvicorn, passlib y python-jose, y generar `uv.lock` ejecutando `uv lock`.
  - [ ] Crear el paquete `src/backend/backend/__init__.py` vacío y el archivo `src/backend/backend/database.py` con la configuración de la sesión de SQLAlchemy (engine, SessionLocal, Base declarativa) y la cadena de conexión a la base de datos.
  - [ ] Crear el archivo `src/backend/backend/main.py` con la instancia de FastAPI, la inclusión de routers de `auth` y `pacientes`, y la creación de tablas al arrancar (Base.metadata.create_all).
  - [ ] Verificar que el servidor arranca correctamente ejecutando `uvicorn backend.main:app --reload` y que la ruta raíz `/` responde con un mensaje de estado.

- [ ] **T-02 Configuración del Proyecto Frontend (Vite + React + TypeScript + Tailwind)** (Cubre Req 1, Req 2, Req 10)
  - [ ] Crear `src/frontend/package.json` con las dependencias de React, ReactDOM, react-router-dom, axios, Vite, TypeScript y Tailwind CSS, y ejecutar `npm install`.
  - [ ] Crear los archivos de configuración `vite.config.ts`, `tsconfig.json`, `tailwind.config.js`, `postcss.config.js` e `index.html` con el punto de montaje de la aplicación React.
  - [ ] Crear `src/frontend/src/main.tsx`, `src/frontend/src/App.tsx` con el enrutador base (react-router-dom) y `src/frontend/src/index.css` con las directivas de Tailwind.
  - [ ] Crear los componentes UI base `src/frontend/src/components/ui/Button.tsx`, `Input.tsx`, `Modal.tsx` y `Badge.tsx` con estilos Tailwind reutilizables.
  - [ ] Crear el componente de layout `src/frontend/src/components/layout/Layout.tsx` con barra de navegación superior y contenedor principal responsivo.
  - [ ] Verificar que la aplicación compila ejecutando `npm run build` sin errores de TypeScript.

## Fase / Sprint 2: Autenticación, Roles y Setup Wizard

- [ ] **T-03 Modelos y Esquemas de Autenticación (Usuario)** (Cubre Req 8, Req 9, Req 10)
  - [ ] Crear `src/backend/backend/auth/models.py` con el modelo SQLAlchemy `Usuario` (id PK, nombre_usuario unique, password_hash, nombre_completo, rol con valores 'admision'|'administrativo'|'medico'|'enfermeria'|'admin_principal', activo bool, creado_en datetime).
  - [ ] Crear `src/backend/backend/auth/schemas.py` con los esquemas Pydantic `AdminCreate` (nombre_usuario, password, nombre_completo), `LoginRequest` y `UsuarioOut`.
  - [ ] Crear `src/backend/backend/auth/__init__.py` vacío para el paquete de autenticación.

- [ ] **T-04 Servicios de Autenticación (AuthService)** (Cubre Req 9, Req 10)
  - [ ] Implementar en `src/backend/backend/auth/services.py` el método `verificar_setup_requerido()` que consulta si existe al menos un usuario en la tabla `Usuario` y retorna `True` si no hay ninguno.
  - [ ] Implementar el método `crear_admin_principal(data: AdminCreate)` que crea un usuario con rol `admin_principal`, hashea la contraseña con passlib (bcrypt) y lo persiste en la base de datos.
  - [ ] Implementar el método `autenticar(nombre_usuario, password)` que valida credenciales contra la base de datos y retorna el objeto `Usuario` autenticado o lanza excepción de credenciales inválidas.
  - [ ] Implementar el método `verificar_permiso(usuario, accion)` que define un mapa de permisos por rol (ej. solo 'medico' puede registrar consultas, 'enfermeria' puede ejecutar órdenes, 'admin_principal' puede ver auditoría) y retorna `True`/`False`.
  - [ ] Implementar el método `registrar_auditoria(usuario_id, expediente_id, accion, detalle)` que persiste un registro en la tabla `RegistroAuditoria` con la fecha actual.
  - [ ] Crear el archivo `src/backend/backend/auth/__init__.py` ya existente y verificar que los servicios importan correctamente.

- [ ] **T-05 Rutas de Autenticación (AuthRouter)** (Cubre Req 9, Req 10)
  - [ ] Crear `src/backend/backend/auth/routes.py` con el endpoint `GET /setup/estado` que llama a `verificar_setup_requerido()` y retorna `{"setup_requerido": bool}`.
  - [ ] Implementar el endpoint `POST /setup/admin` que recibe `AdminCreate`, llama a `crear_admin_principal()` y retorna el usuario creado.
  - [ ] Implementar el endpoint `POST /auth/login` que recibe `LoginRequest`, llama a `autenticar()` y retorna un token JWT firmado con la identidad y rol del usuario.
  - [ ] Implementar un middleware/dependencia de autenticación que decodifique el token JWT y exponga el usuario actual en cada request protegido.
  - [ ] Verificar con pruebas manuales (curl o Postman) que los tres endpoints responden correctamente.

- [ ] **T-06 Frontend: Setup Wizard y Login** (Cubre Req 10)
  - [ ] Crear `src/frontend/src/api/auth.ts` con funciones `getSetupEstado()`, `crearAdminPrincipal(data)` y `login(credenciales)` que consumen los endpoints del backend.
  - [ ] Crear `src/frontend/src/context/AuthContext.tsx` que almacene el token JWT y los datos del usuario autenticado en localStorage y exponga métodos `login`, `logout` y `getUsuario`.
  - [ ] Crear la página `src/frontend/src/pages/SetupWizard.tsx` que consulta `GET /setup/estado` al montar, muestra un formulario de creación de administrador si `setup_requerido=true`, y redirige al login tras crear la cuenta.
  - [ ] Crear la página `src/frontend/src/pages/Login.tsx` con formulario de nombre de usuario y contraseña que llama a `login()` y redirige según el rol del usuario.
  - [ ] Configurar en `App.tsx` la lógica de enrutamiento que muestra `SetupWizard` si el setup es requerido, `Login` si no hay sesión, y las páginas protegidas si hay sesión activa.
  - [ ] Verificar el flujo completo: primera ejecución muestra SetupWizard, tras crear admin redirige a Login, y tras autenticarse accede a la aplicación.

## Fase / Sprint 3: Registro de Pacientes y Expediente Clínico

- [ ] **T-07 Modelos de Pacientes y Expediente Clínico** (Cubre Req 1, Req 2)
  - [ ] Crear `src/backend/backend/pacientes/__init__.py` vacío para el paquete de pacientes.
  - [ ] Crear `src/backend/backend/pacientes/models.py` con el modelo SQLAlchemy `Paciente` (id PK, identidad_unica unique, nombre_completo, fecha_nacimiento, genero, tipo_documento, numero_documento unique, telefono, email optional, direccion, grupo_sanguineo optional, activo bool default True, creado_en datetime).
  - [ ] Definir en el mismo `models.py` el modelo `ExpedienteClinico` (id PK, paciente_id FK -> Paciente, creado_en, ultima_actualizacion) con relación uno-a-uno a `Paciente`.
  - [ ] Definir el modelo `EstanciaHospitalaria` (id PK, expediente_id FK -> ExpedienteClinico, servicio, ubicacion, fecha_ingreso, fecha_alta optional, estado con valores 'ingresado'|'transferido'|'dado_de_alta', motivo optional).
  - [ ] Definir el modelo `ConsultaMedica` (id PK, expediente_id FK, medico_id FK -> Usuario, fecha, motivo_consulta, exploracion, notas optional).
  - [ ] Definir el modelo `Diagnostico` (id PK, expediente_id FK, consulta_id FK optional, codigo, descripcion, fecha).
  - [ ] Definir el modelo `AlergiaAntecedente` (id PK, expediente_id FK, tipo con valores 'alergia'|'antecedente', descripcion, fecha_registro).
  - [ ] Definir el modelo `OrdenMedica` (id PK, expediente_id FK, medico_id FK, tipo con valores 'laboratorio'|'imagen'|'medicamento', descripcion, estado con valores 'pendiente'|'ejecutada', fecha_generacion, fecha_ejecucion optional, ejecutada_por FK optional).
  - [ ] Definir el modelo `ResultadoClinico` (id PK, expediente_id FK, orden_id FK optional, tipo con valores 'laboratorio'|'imagen', titulo, contenido, fecha_resultado).
  - [ ] Definir el modelo `RegistroAuditoria` (id PK, usuario_id FK -> Usuario, expediente_id FK -> ExpedienteClinico, accion con valores 'acceso'|'modificacion', detalle_cambio optional, fecha).
  - [ ] Verificar que todas las tablas se crean correctamente al reiniciar el servidor y que las relaciones FK son válidas.

- [ ] **T-08 Esquemas Pydantic de Pacientes** (Cubre Req 1, Req 2)
  - [ ] Crear `src/backend/backend/pacientes/schemas.py` con el esquema `PacienteCreate` (nombre_completo, fecha_nacimiento, genero, tipo_documento, numero_documento, telefono, email optional, direccion, grupo_sanguineo optional) con validaciones de formato.
  - [ ] Definir el esquema `PacienteOut` que extiende `PacienteCreate` e incluye `id`, `identidad_unica`, `activo` y `creado_en`.
  - [ ] Definir los esquemas `ConsultaCreate`, `DiagnosticoCreate`, `AlergiaCreate`, `OrdenCreate`, `ResultadoCreate` e `IngresoCreate` con los campos necesarios para cada operación.
  - [ ] Definir el esquema `HistorialOut` que agrupa el expediente completo: datos del paciente, consultas, diagnósticos, alergias/antecedentes, órdenes médicas, resultados y estancias hospitalarias.

- [ ] **T-09 Servicios de Pacientes (PacienteService)** (Cubre Req 1, Req 2, Req 7)
  - [ ] Implementar en `src/backend/backend/pacientes/services.py` el método `prevenir_duplicado(numero_documento)` que busca un paciente existente por `numero_documento` y retorna el registro encontrado o `None`.
  - [ ] Implementar el método `registrar_paciente(data: PacienteCreate)` que primero llama a `prevenir_duplicado()`, si encuentra duplicado lanza excepción de conflicto, si no genera `identidad_unica` (UUID o secuencia), crea el `Paciente`, y llama a `generar_expediente()`.
  - [ ] Implementar el método `generar_expediente(paciente_id)` que crea un `ExpedienteClinico` asociado al paciente y lo persiste.
  - [ ] Implementar el método `buscar_paciente(termino)` que busca por nombre, número de documento o identidad única usando filtros LIKE/ILIKE y retorna una lista de `PacienteOut`.
  - [ ] Implementar el método `obtener_paciente_por_identidad(identidad)` que retorna el paciente por su `identidad_unica`.

- [ ] **T-10 Servicios de Expediente (ExpedienteService)** (Cubre Req 3, Req 4, Req 5, Req 6, Req 7)
  - [ ] Implementar en `src/backend/backend/pacientes/services.py` (o archivo separado) el método `registrar_consulta(data: ConsultaCreate)` que crea una `ConsultaMedica` asociada al expediente y actualiza `ultima_actualizacion`.
  - [ ] Implementar el método `registrar_diagnostico(data: DiagnosticoCreate)` que crea un `Diagnostico` asociado al expediente (y opcionalmente a una consulta).
  - [ ] Implementar el método `registrar_alergia_antecedente(data: AlergiaCreate)` que crea un `AlergiaAntecedente` con tipo 'alergia' o 'antecedente'.
  - [ ] Implementar el método `generar_orden_medica(data: OrdenCreate)` que crea una `OrdenMedica` con estado 'pendiente' y fecha_generacion actual.
  - [ ] Implementar el método `ejecutar_orden(orden_id, usuario_id)` que cambia el estado de la orden a 'ejecutada', registra fecha_ejecucion y ejecutada_por.
  - [ ] Implementar el método `centralizar_resultado(data: ResultadoCreate)` que crea un `ResultadoClinico` asociado al expediente.
  - [ ] Implementar el método `gestionar_ingreso(data: IngresoCreate)` que crea una `EstanciaHospitalaria` con estado 'ingresado'.
  - [ ] Implementar el método `gestionar_transferencia(estancia_id, nuevo_servicio)` que actualiza el servicio/ubicación de la estancia y cambia estado a 'transferido'.
  - [ ] Implementar el método `gestionar_alta(estancia_id)` que establece fecha_alta y cambia estado a 'dado_de_alta'.
  - [ ] Implementar el método `obtener_historial_completo(expediente_id)` que consulta y agrupa todas las entidades relacionadas (consultas, diagnósticos, alergias, órdenes, resultados, estancias) en un `HistorialOut`.

- [ ] **T-11 Rutas de Pacientes y Expediente (PacienteRouter)** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Crear `src/backend/backend/pacientes/routes.py` con el endpoint `POST /pacientes` que recibe `PacienteCreate`, verifica permiso de rol 'admision' o 'admin_principal', llama a `registrar_paciente()` y retorna `PacienteOut`.
  - [ ] Implementar el endpoint `GET /pacientes/buscar?termino=` que llama a `buscar_paciente()` y retorna la lista de resultados.
  - [ ] Implementar el endpoint `GET /pacientes/{id}` que retorna el paciente por ID.
  - [ ] Implementar el endpoint `GET /pacientes/{id}/expediente` que registra auditoría de acceso y llama a `obtener_historial_completo()`.
  - [ ] Implementar el endpoint `POST /expediente/{id}/consultas` que verifica rol 'medico', llama a `registrar_consulta()` y registra auditoría de modificación.
  - [ ] Implementar el endpoint `POST /expediente/{id}/diagnosticos` que verifica rol 'medico', llama a `registrar_diagnostico()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/alergias` que verifica rol 'medico', llama a `registrar_alergia_antecedente()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/ordenes` que verifica rol 'medico', llama a `generar_orden_medica()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/ordenes/{orden_id}/ejecutar` que verifica rol 'enfermeria' o 'medico', llama a `ejecutar_orden()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/resultados` que verifica rol 'medico' o 'admin_principal', llama a `centralizar_resultado()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/ingresos` que verifica rol 'administrativo' o 'admin_principal', llama a `gestionar_ingreso()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/ingresos/{estancia_id}/transferir` que verifica rol 'administrativo', llama a `gestionar_transferencia()` y registra auditoría.
  - [ ] Implementar el endpoint `POST /expediente/{id}/ingresos/{estancia_id}/alta` que verifica rol 'administrativo', llama a `gestionar_alta()` y registra auditoría.
  - [ ] Implementar el endpoint `GET /auditoria` que verifica rol 'admin_principal' y retorna la lista de registros de auditoría.
  - [ ] Verificar con pruebas manuales que cada endpoint responde correctamente y que los permisos por rol se aplican (usuario sin permiso recibe 403).

## Fase / Sprint 4: Frontend de Pacientes y Expediente

- [ ] **T-12 Frontend: API Client y Páginas de Pacientes** (Cubre Req 1, Req 2, Req 7)
  - [ ] Crear `src/frontend/src/api/client.ts` con la configuración base de axios (baseURL, interceptor para añadir token JWT en headers, manejo de errores 401).
  - [ ] Crear `src/frontend/src/api/pacientes.ts` con funciones `registrarPaciente(data)`, `buscarPacientes(termino)`, `obtenerPaciente(id)`, `obtenerHistorial(id)`, `registrarConsulta(id, data)`, `registrarDiagnostico(id, data)`, `registrarAlergia(id, data)`, `generarOrden(id, data)`, `ejecutarOrden(id, ordenId)`, `centralizarResultado(id, data)`, `gestionarIngreso(id, data)`, `transferirPaciente(id, estanciaId, servicio)`, `darAlta(id, estanciaId)` y `listarAuditoria()`.
  - [ ] Crear la página `src/frontend/src/pages/Pacientes/PacienteList.tsx` con tabla de pacientes, campo de búsqueda por término y botón de "Nuevo Paciente".
  - [ ] Crear la página `src/frontend/src/pages/Pacientes/PacienteForm.tsx` con formulario de registro de paciente (datos demográficos, contacto, identificación) que valida campos obligatorios y envía a `registrarPaciente()`.
  - [ ] Crear la página `src/frontend/src/pages/Pacientes/PacienteDetail.tsx` que muestra los datos del paciente seleccionado y enlaces a su expediente.
  - [ ] Verificar el flujo de registro: crear un paciente nuevo desde el formulario y confirmar que aparece en la lista.

- [ ] **T-13 Frontend: Vista de Expediente Clínico** (Cubre Req 4, Req 5, Req 6, Req 7)
  - [ ] Crear la página `src/frontend/src/pages/Expediente/ExpedienteView.tsx` que carga `obtenerHistorial(id)` y muestra el historial completo del paciente en secciones: Datos del Paciente, Consultas, Diagnósticos, Alergias/Antecedentes, Órdenes Médicas, Resultados y Estancias Hospitalarias.
  - [ ] Crear la página `src/frontend/src/pages/Expediente/ConsultaForm.tsx` con formulario modal para registrar una consulta médica (motivo, exploración, notas) que llama a `registrarConsulta()`.
  - [ ] Crear la página `src/frontend/src/pages/Expediente/OrdenMedicaForm.tsx` con formulario modal para generar una orden médica (tipo: laboratorio/imagen/medicamento, descripción) que llama a `generarOrden()`.
  - [ ] Crear la página `src/frontend/src/pages/Expediente/IngresoForm.tsx` con formulario modal para gestionar ingreso (servicio, ubicación) y acciones de transferencia/alta que llaman a los endpoints correspondientes.
  - [ ] Integrar los formularios modales en `ExpedienteView.tsx` con botones contextuales según el rol del usuario autenticado (médico puede registrar consultas/órdenes, enfermería puede ejecutar órdenes, administrativo gestiona ingresos).
  - [ ] Verificar que al cargar el expediente se muestran todas las secciones con datos reales de la API.

- [ ] **T-14 Frontend: Vista de Auditoría** (Cubre Req 8)
  - [ ] Crear la página `src/frontend/src/pages/Auditoria/AuditoriaView.tsx` que llama a `listarAuditoria()` y muestra una tabla con usuario, expediente, acción (acceso/modificación), detalle y fecha.
  - [ ] Restringir el acceso a la página de auditoría solo para usuarios con rol `admin_principal` mediante guard de rutas en `App.tsx`.
  - [ ] Verificar que la página de auditoría muestra correctamente los registros de acceso y modificación generados durante las pruebas.

## Fase / Sprint 5: Integración, Pruebas y Verificación Final

- [ ] **T-15 Pruebas de Integración Backend-Frontend** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9, Req 10)
  - [ ] Ejecutar el flujo completo de Setup Wizard: primera ejecución sin usuarios muestra el asistente, crear admin principal y verificar que el sistema permite login posterior.
  - [ ] Ejecutar el flujo de registro de paciente: crear un paciente nuevo, verificar que se genera su expediente automáticamente y que aparece en la búsqueda.
  - [ ] Ejecutar el flujo de prevención de duplicados: intentar registrar un paciente con el mismo número de documento y verificar que el sistema rechaza la operación.
  - [ ] Ejecutar el flujo clínico: registrar una consulta, un diagnóstico, una alergia, generar una orden médica, ejecutarla como enfermería y centralizar un resultado.
  - [ ] Ejecutar el flujo de gestión hospitalaria: registrar un ingreso, transferir a otro servicio y dar de alta al paciente.
  - [ ] Ejecutar el flujo de auditoría: acceder al expediente de un paciente y verificar que el evento de acceso queda registrado en la vista de auditoría.
  - [ ] Ejecutar el flujo de permisos: intentar acceder a operaciones restringidas con un rol sin permisos y verificar que el sistema deniega el acceso (HTTP 403).
  - [ ] Verificar que la aplicación es responsiva y accesible desde un navegador de escritorio y desde una tablet (viewport móvil).
  - [ ] Corregir cualquier bug o error encontrado durante las pruebas y confirmar que todos los criterios de aceptación de los 10 requisitos se cumplen.
