# Tareas: Gestión de Pacientes y Propietarios

## Fase / Sprint 1: Configuración del Proyecto y Base de Datos

- [ ] **T-01 Configuración del Backend FastAPI y Base de Datos** (Cubre Req 1, Req 2, Req 8)
  - [ ] Crear el archivo `src/backend/pyproject.toml` con las dependencias de FastAPI, SQLAlchemy (async), Pydantic, uvicorn y passlib/bcrypt, y generar `uv.lock` con `uv lock`.
  - [ ] Crear `src/backend/backend/__init__.py` y `src/backend/backend/database.py` configurando la conexión asíncrona a la base de datos SQLite/PostgreSQL con `create_async_engine` y `async_sessionmaker`.
  - [ ] Crear `src/backend/backend/main.py` con la instancia de FastAPI, registro de routers y configuración de CORS para el frontend.
  - [ ] Crear el paquete `src/backend/backend/pacientes_propietarios/__init__.py` vacío para el módulo.

- [ ] **T-02 Configuración del Frontend Vite + React + TypeScript** (Cubre Req 1, Req 2, Req 8)
  - [ ] Crear `src/frontend/package.json` con dependencias de React, ReactDOM, react-router-dom, axios y Tailwind CSS, y ejecutar `npm install`.
  - [ ] Crear `src/frontend/vite.config.ts`, `src/frontend/tsconfig.json`, `src/frontend/tailwind.config.js`, `src/frontend/postcss.config.js` e `index.html` con la configuración base del proyecto.
  - [ ] Crear `src/frontend/src/main.tsx`, `src/frontend/src/index.css` y `src/frontend/src/App.tsx` con el router principal y las rutas base de la aplicación.

- [ ] **T-03 Definición de Modelos ORM (SQLAlchemy)** (Cubre Req 1, Req 2, Req 3, Req 5, Req 6, Req 7, Req 8)
  - [ ] Crear `src/backend/backend/pacientes_propietarios/models.py` con la entidad `Especie` (id PK, nombre unique, descripcion opcional).
  - [ ] Definir la entidad `Propietario` en `models.py` con atributos: id PK, nombre_completo, documento_identidad (unique), telefono, email, direccion, consentimiento_datos (bool default False), fecha_consentimiento (datetime opcional), fecha_registro, activo (bool default True).
  - [ ] Definir la entidad `Paciente` en `models.py` con atributos: id PK, nombre, especie_id (FK -> Especie), raza, fecha_nacimiento (date opcional), edad_estimada (str opcional), sexo, color, chip (opcional unique), microchip (opcional unique), tatuaje (opcional), propietario_id (FK -> Propietario), peso_actual (float), fecha_registro, activo (bool default True).
  - [ ] Definir la entidad `HistorialPeso` en `models.py` con atributos: id PK, paciente_id (FK -> Paciente), peso (float), fecha_registro (datetime).
  - [ ] Definir la entidad `Alergia` en `models.py` con atributos: id PK, paciente_id (FK -> Paciente), descripcion, fecha_registro.
  - [ ] Definir la entidad `CondicionCronica` en `models.py` con atributos: id PK, paciente_id (FK -> Paciente), descripcion, fecha_diagnostico (date), fecha_registro.
  - [ ] Definir el enum `Rol` en `models.py` con valores: administrador, veterinario, recepcion.
  - [ ] Definir la entidad `Usuario` en `models.py` con atributos: id PK, nombre_usuario (unique), password_hash, rol (enum Rol), nombre_completo, email, activo (bool default True), fecha_creacion.
  - [ ] Crear la función `create_all` o migración inicial que genere las tablas en la base de datos al arrancar la aplicación.

- [ ] **T-04 Definición de Schemas Pydantic** (Cubre Req 1, Req 2, Req 3, Req 5, Req 6, Req 7, Req 8)
  - [ ] Crear `src/backend/backend/pacientes_propietarios/schemas.py` con los schemas de entrada/salida para `Especie` (EspecieCreate, EspecieOut).
  - [ ] Definir `PropietarioCreate` (nombre_completo, documento_identidad, telefono, email, direccion, consentimiento_datos) y `PropietarioOut` (todos los campos + fecha_registro).
  - [ ] Definir `PropietarioUpdate` (telefono, email, direccion opcionales) para edición de contacto.
  - [ ] Definir `PacienteCreate` (nombre, especie_id, raza, fecha_nacimiento/edad_estimada, sexo, color, chip, microchip, tatuaje, propietario_id, peso_actual) y `PacienteOut`.
  - [ ] Definir `PacienteUpdate` (campos demográficos editables) y `PesoUpdate` (peso float).
  - [ ] Definir `HistorialPesoOut`, `AlergiaOut`, `CondicionCronicaOut` y `FichaPacienteOut` (agregando datos demográficos, historial de peso, alergias, condiciones crónicas y datos del propietario).
  - [ ] Definir `AdminSetupCreate`, `UsuarioCreate` y `UsuarioOut` para la gestión de usuarios del asistente inicial.

## Fase / Sprint 2: Servicios de Negocio Backend

- [ ] **T-05 Implementación de PropietarioService** (Cubre Req 1, Req 3, Req 5, Req 7)
  - [ ] Implementar `crear_propietario(data: PropietarioCreate)` en `services.py` que valide que `consentimiento_datos` sea True (si no, lanzar error), verifique que `documento_identidad` no exista previamente (si existe, retornar notificación), y persista el registro con `fecha_consentimiento` y `fecha_registro` automáticos.
  - [ ] Implementar `buscar_por_documento(doc: str)` que consulte por `documento_identidad` exacto y retorne el propietario existente o None.
  - [ ] Implementar `editar_contacto(propietario_id, data: PropietarioUpdate)` que actualice telefono/email/direccion y valide que el documento no se duplique si se intenta cambiar.
  - [ ] Implementar `otorgar_consentimiento(propietario_id)` que establezca `consentimiento_datos=True` y registre `fecha_consentimiento` con la fecha/hora actual.
  - [ ] Implementar `listar_propietarios()` que retorne todos los propietarios activos.

- [ ] **T-06 Implementación de PacienteService** (Cubre Req 2, Req 3, Req 4, Req 5, Req 6)
  - [ ] Implementar `crear_paciente(data: PacienteCreate)` que valide que el propietario asociado tenga `consentimiento_datos=True` (si no, impedir creación), verifique que chip/microchip no existan previamente (si existen, notificar), cree el paciente y registre el peso inicial como primera entrada en `HistorialPeso`.
  - [ ] Implementar `buscar_pacientes(criterio: str, tipo: str)` que soporte búsqueda por nombre (coincidencia parcial), por chip/microchip (coincidencia exacta) y por nombre del propietario (coincidencia parcial vía join con Propietario).
  - [ ] Implementar `editar_paciente(paciente_id, data: PacienteUpdate)` que actualice los datos demográficos editables del paciente.
  - [ ] Implementar `actualizar_peso(paciente_id, peso: float)` que actualice `peso_actual` del paciente y cree una nueva entrada en `HistorialPeso` conservando los valores históricos.
  - [ ] Implementar `obtener_ficha(paciente_id)` que retorne un `FichaPacienteOut` con datos demográficos, historial de peso completo, alergias, condiciones crónicas y datos del propietario asociado.
  - [ ] Implementar `listar_pacientes()` que retorne todos los pacientes activos.

- [ ] **T-07 Implementación de SetupService** (Cubre Req 8)
  - [ ] Implementar `requiere_configuracion_inicial()` que consulte si existe al menos un usuario en la tabla `Usuario` y retorne True si no hay ninguno.
  - [ ] Implementar `crear_admin_inicial(data: AdminSetupCreate)` que cree el primer usuario con rol `administrador`, hash de contraseña con bcrypt/passlib y valide que no existan usuarios previos.
  - [ ] Implementar `listar_usuarios()` que retorne todos los usuarios registrados.
  - [ ] Implementar `crear_usuario(data: UsuarioCreate)` que cree usuarios adicionales con roles diferenciados (veterinario, recepcion, administrador) y hash de contraseña.

## Fase / Sprint 3: Routers y Endpoints API

- [ ] **T-08 Implementación de PropietarioRouter** (Cubre Req 1, Req 3, Req 5, Req 7)
  - [ ] Crear `src/backend/backend/pacientes_propietarios/routes.py` con el router de propietarios registrando `POST /propietarios` que invoque `crear_propietario`.
  - [ ] Registrar `GET /propietarios` que invoque `listar_propietarios` y `GET /propietarios/{id}` que retorne un propietario por ID.
  - [ ] Registrar `PUT /propietarios/{id}` que invoque `editar_contacto` con validación de duplicidad de documento.
  - [ ] Registrar `POST /propietarios/{id}/consentimiento` que invoque `otorgar_consentimiento`.
  - [ ] Registrar el router de propietarios en `main.py` de la aplicación FastAPI.

- [ ] **T-09 Implementación de PacienteRouter** (Cubre Req 2, Req 3, Req 4, Req 5, Req 6)
  - [ ] Registrar `POST /pacientes` en `routes.py` que invoque `crear_paciente` con validación de consentimiento del propietario y duplicidad de chip/microchip.
  - [ ] Registrar `GET /pacientes` que invoque `listar_pacientes` y `GET /pacientes/{id}` que retorne un paciente por ID.
  - [ ] Registrar `GET /pacientes/buscar?criterio=&tipo=` que invoque `buscar_pacientes` con los tipos: nombre, chip, propietario.
  - [ ] Registrar `GET /pacientes/{id}/ficha` que invoque `obtener_ficha` y retorne el `FichaPacienteOut` completo.
  - [ ] Registrar `PUT /pacientes/{id}` que invoque `editar_paciente` y `PUT /pacientes/{id}/peso` que invoque `actualizar_peso`.
  - [ ] Registrar el router de pacientes en `main.py` de la aplicación FastAPI.

- [ ] **T-10 Implementación de SetupRouter** (Cubre Req 8)
  - [ ] Registrar `GET /setup/estado` que invoque `requiere_configuracion_inicial` y retorne si el sistema requiere configuración inicial.
  - [ ] Registrar `POST /setup/admin` que invoque `crear_admin_inicial` para crear el administrador principal.
  - [ ] Registrar `GET /usuarios` que invoque `listar_usuarios` y `POST /usuarios` que invoque `crear_usuario`.
  - [ ] Registrar el router de setup en `main.py` de la aplicación FastAPI.

## Fase / Sprint 4: Frontend - Cliente API y Tipos

- [ ] **T-11 Configuración del Cliente API y Tipos TypeScript** (Cubre Req 1, Req 2, Req 4, Req 5, Req 6, Req 8)
  - [ ] Crear `src/frontend/src/api/client.ts` con la instancia de axios configurada con la URL base del backend y manejo de errores.
  - [ ] Crear `src/frontend/src/types/index.ts` con las interfaces TypeScript: `Especie`, `Propietario`, `Paciente`, `HistorialPeso`, `Alergia`, `CondicionCronica`, `FichaPaciente`, `Usuario`, `Rol` y los tipos de payload para creación/edición.
  - [ ] Crear `src/frontend/src/api/pacientes.ts` con funciones API para: crear propietario, listar propietarios, buscar propietario por documento, editar contacto, otorgar consentimiento, crear paciente, listar pacientes, buscar pacientes, obtener ficha, editar paciente y actualizar peso.
  - [ ] Crear `src/frontend/src/context/AuthContext.tsx` con el contexto de autenticación que verifique el estado de configuración inicial (`GET /setup/estado`) y gestione el estado de usuario autenticado.

## Fase / Sprint 5: Frontend - Componentes y Páginas

- [ ] **T-12 Implementación de SetupWizard (Asistente de Configuración Inicial)** (Cubre Req 8)
  - [ ] Crear `src/frontend/src/pages/SetupWizard.tsx` con el formulario paso a paso para crear el administrador principal (nombre_usuario, nombre_completo, email, password, confirmación).
  - [ ] Implementar la lógica que al montar el componente consulte `GET /setup/estado` y si no requiere configuración redirija al login/acceso normal.
  - [ ] Implementar la llamada a `POST /setup/admin` al completar el formulario y redirigir al acceso normal tras crear el administrador.
  - [ ] Agregar en `SetupWizard.tsx` la sección de gestión de usuarios con roles (veterinario, recepcion, administrador) invocando `POST /usuarios` y `GET /usuarios`.

- [ ] **T-13 Implementación de PropietarioForm** (Cubre Req 1, Req 3, Req 7)
  - [ ] Crear `src/frontend/src/components/pacientes/PropietarioForm.tsx` con campos para nombre_completo, documento_identidad, telefono, email, direccion y checkbox de consentimiento de datos personales.
  - [ ] Implementar validación de que el consentimiento esté marcado para habilitar el botón de envío.
  - [ ] Implementar la lógica de búsqueda por documento de identidad al escribir (debounce) que notifique si el propietario ya existe y permita seleccionarlo en lugar de crear duplicado.
  - [ ] Implementar el envío del formulario invocando `POST /propietarios` y manejo de errores de duplicidad de documento.

- [ ] **T-14 Implementación de PacienteForm** (Cubre Req 2, Req 3)
  - [ ] Crear `src/frontend/src/components/pacientes/PacienteForm.tsx` con campos para nombre, especie (dropdown desde lista de especies), raza, fecha_nacimiento/edad_estimada, sexo, color, chip, microchip, tatuaje y peso inicial.
  - [ ] Integrar `PropietarioForm` dentro de `PacienteForm` para permitir seleccionar un propietario existente o crear uno nuevo en el mismo proceso.
  - [ ] Implementar validación de que el propietario seleccionado tenga consentimiento otorgado antes de permitir el envío.
  - [ ] Implementar el envío invocando `POST /pacientes` y manejo de errores de chip/microchip duplicado.

- [ ] **T-15 Implementación de PacienteSearch** (Cubre Req 4)
  - [ ] Crear `src/frontend/src/components/pacientes/PacienteSearch.tsx` con campo de búsqueda y selector de tipo (nombre, chip, propietario).
  - [ ] Implementar búsqueda con debounce invocando `GET /pacientes/buscar?criterio=&tipo=` y mostrar resultados en lista.
  - [ ] Implementar la lógica de "no resultados" que permita al usuario proceder con el registro de un nuevo paciente.
  - [ ] Implementar la presentación de resultados coincidentes para que el usuario verifique si el paciente ya tiene expediente antes de crear uno nuevo.

- [ ] **T-16 Implementación de PacienteCard y FichaPaciente** (Cubre Req 6)
  - [ ] Crear `src/frontend/src/components/pacientes/PacienteCard.tsx` que muestre resumen del paciente (nombre, especie, raza, sexo, chip) con enlace a la ficha completa.
  - [ ] Crear `src/frontend/src/components/pacientes/FichaPaciente.tsx` que muestre la ficha completa del paciente: datos demográficos, historial de peso (tabla con valores y fechas), alergias conocidas, condiciones crónicas y datos del propietario asociado con contacto.
  - [ ] Implementar la carga de datos invocando `GET /pacientes/{id}/ficha` y renderizado de todos los bloques de información.

- [ ] **T-17 Implementación de AppLayout y Páginas Principales** (Cubre Req 1, Req 2, Req 4, Req 5, Req 6)
  - [ ] Crear `src/frontend/src/components/layout/AppLayout.tsx` con la barra de navegación lateral/superior con enlaces a Pacientes, Propietarios y configuración.
  - [ ] Crear `src/frontend/src/pages/PacientesPage.tsx` que integre `PacienteSearch`, `PacienteForm` y la lista de pacientes con `PacienteCard`.
  - [ ] Crear `src/frontend/src/pages/PacienteDetailPage.tsx` que muestre la `FichaPaciente` completa y permita editar datos demográficos y actualizar peso (invocando `PUT /pacientes/{id}` y `PUT /pacientes/{id}/peso`).
  - [ ] Crear `src/frontend/src/pages/PropietariosPage.tsx` que liste propietarios, permita editar contacto (invocando `PUT /propietarios/{id}`) y otorgar consentimiento (invocando `POST /propietarios/{id}/consentimiento`).
  - [ ] Actualizar `src/frontend/src/App.tsx` para registrar las rutas de las páginas creadas y el flujo de SetupWizard condicional según el estado de configuración inicial.

## Fase / Sprint 6: Integración, Pruebas y Verificación Final

- [ ] **T-18 Pruebas de Integración Backend** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8)
  - [ ] Escribir y ejecutar pruebas unitarias para `PropietarioService` cubriendo: creación con consentimiento, rechazo sin consentimiento, detección de documento duplicado, edición de contacto y otorgamiento de consentimiento.
  - [ ] Escribir y ejecutar pruebas unitarias para `PacienteService` cubriendo: creación con propietario válido, rechazo con propietario sin consentimiento, detección de chip/microchip duplicado, registro de peso inicial en historial, actualización de peso con nueva entrada de historial, búsqueda por nombre/chip/propietario y obtención de ficha completa.
  - [ ] Escribir y ejecutar pruebas unitarias para `SetupService` cubriendo: detección de configuración inicial requerida, creación de admin inicial y creación de usuarios con roles.
  - [ ] Ejecutar pruebas de endpoints HTTP con TestClient de FastAPI para verificar que todos los routers respondan correctamente.

- [ ] **T-19 Pruebas de Integración Frontend y Verificación End-to-End** (Cubre Req 1, Req 2, Req 4, Req 5, Req 6, Req 7, Req 8)
  - [ ] Verificar manualmente el flujo del SetupWizard: al arrancar sin usuarios se muestra el asistente, se crea el admin y se redirige al acceso normal.
  - [ ] Verificar el flujo de registro de propietario con consentimiento y la notificación de documento duplicado.
  - [ ] Verificar el flujo de registro de paciente con propietario existente o nuevo, y la notificación de chip duplicado.
  - [ ] Verificar la búsqueda de pacientes por nombre, chip y propietario, y el flujo de "no resultados" para crear nuevo.
  - [ ] Verificar la edición de datos de propietario y paciente, y la actualización de peso con historial.
  - [ ] Verificar la visualización de la ficha completa del paciente con historial de peso, alergias, condiciones crónicas y datos del propietario.
  - [ ] Ejecutar `npm run build` en el frontend y confirmar que compila sin errores de TypeScript.
