# Requisitos: Gestión de Pacientes y Propietarios

## Requisitos

### Requisito 1: Registro de Propietarios
**Objetivo:** Como Recepcionista, quiero registrar a un propietario (tutor legal) con sus datos demográficos y de contacto, para establecer la identidad del tutor legal que será referenciada por los pacientes y demás módulos.

#### Criterios de Aceptación
1. When un recepcionista registra un nuevo propietario, the system shall capturar y almacenar nombre, documento de identidad, teléfono, correo electrónico y dirección como datos obligatorios del propietario.
2. If el documento de identidad del propietario ya existe en el registro maestro, the system shall notificar al usuario sobre la existencia previa y permitir asociar el nuevo paciente a ese propietario existente en lugar de crear un duplicado.
3. When un propietario es registrado, the system shall requerir el consentimiento explícito del propietario para el tratamiento de sus datos personales conforme a la normativa local de protección de datos antes de completar el registro.
4. If el propietario no otorga su consentimiento explícito para el tratamiento de datos personales, the system shall impedir la finalización del registro del propietario.
5. The system shall almacenar el registro del propietario como entidad única y referenciable por los demás módulos del sistema.

### Requisito 2: Registro de Pacientes
**Objetivo:** Como Recepcionista, quiero registrar un nuevo paciente (mascota) con sus datos demográficos, especie, raza, peso y datos de identificación, para establecer el expediente maestro del animal en la clínica.

#### Criterios de Aceptación
1. When un recepcionista registra un nuevo paciente, the system shall capturar y almacenar especie, raza, edad, peso, sexo, color y datos de identificación (chip, microchip o tatuaje) como parte del registro del paciente.
2. When un paciente es registrado, the system shall asociarlo obligatoriamente a un propietario existente o a uno recién creado en el mismo proceso de registro.
3. If el paciente posee un número de chip o microchip que ya está registrado en el sistema, the system shall notificar al usuario sobre la existencia previa de ese identificador para evitar duplicidades.
4. When se registra el peso inicial del paciente, the system shall almacenar ese valor como la primera entrada del historial de peso del paciente.
5. The system shall almacenar el registro del paciente como entidad única y referenciable por los demás módulos del sistema.

### Requisito 3: Asociación Propietario-Paciente
**Objetivo:** Como Recepcionista, quiero asociar uno o más pacientes a un propietario y gestionar la relación propietario-paciente, para reflejar correctamente la tenencia legal de cada animal.

#### Criterios de Aceptación
1. When un propietario es asociado a un paciente, the system shall permitir que un mismo propietario tenga uno o más pacientes asociados a su registro.
2. When un paciente es asociado a un propietario, the system shall registrar la relación propietario-paciente como parte de la fuente de verdad de identidad del animal.
3. If se intenta asociar un paciente a un propietario que no ha otorgado su consentimiento para el tratamiento de datos personales, the system shall impedir la asociación hasta que el consentimiento sea otorgado.
4. The system shall mantener la relación propietario-paciente como referencia estable para los demás módulos del sistema.

### Requisito 4: Búsqueda de Pacientes para Evitar Duplicidades
**Objetivo:** Como Recepcionista, quiero buscar pacientes existentes por nombre, chip o nombre del propietario, para verificar si ya tienen expediente en la clínica y evitar registros duplicados.

#### Criterios de Aceptación
1. When un recepcionista busca un paciente por nombre, the system shall retornar los pacientes cuyo nombre coincida total o parcialmente con el criterio de búsqueda.
2. When un recepcionista busca un paciente por número de chip o microchip, the system shall retornar el paciente que posea exactamente ese identificador si existe en el registro.
3. When un recepcionista busca un paciente por nombre del propietario, the system shall retornar los pacientes asociados a propietarios cuyo nombre coincida total o parcialmente con el criterio de búsqueda.
4. If la búsqueda no retorna resultados, the system shall permitir al usuario proceder con el registro de un nuevo paciente.
5. If la búsqueda retorna uno o más resultados coincidentes, the system shall presentarlos al usuario para que verifique si el paciente ya tiene expediente antes de crear un registro nuevo.

### Requisito 5: Edición de Datos de Propietario y Paciente
**Objetivo:** Como Administrador, quiero editar los datos de contacto del propietario y los datos demográficos del paciente cuando cambian, para mantener la información del registro maestro actualizada.

#### Criterios de Aceptación
1. When un administrador edita los datos de contacto de un propietario (teléfono, correo electrónico o dirección), the system shall actualizar el registro del propietario con los nuevos valores.
2. When un administrador edita los datos demográficos de un paciente (incluyendo peso), the system shall actualizar el registro del paciente con los nuevos valores.
3. When se actualiza el peso de un paciente, the system shall registrar el nuevo valor como una nueva entrada en el historial de peso del paciente, conservando los valores históricos anteriores.
4. If se intenta editar el documento de identidad de un propietario a un valor que ya existe en otro registro, the system shall impedir la actualización para evitar duplicidad de identidad.
5. The system shall conservar un registro de los cambios realizados sobre los datos demográficos del paciente y de contacto del propietario para mantener la trazabilidad de la información.

### Requisito 6: Visualización de la Ficha Completa del Paciente
**Objetivo:** Como Veterinario, quiero consultar la ficha completa de un paciente con su historial de peso, alergias conocidas y condiciones crónicas, para tomar decisiones informadas durante la atención.

#### Criterios de Aceptación
1. When un veterinario consulta la ficha de un paciente, the system shall mostrar los datos demográficos del paciente (especie, raza, edad, sexo, color y datos de identificación).
2. When un veterinario consulta la ficha de un paciente, the system shall mostrar el historial de peso completo del paciente con sus valores y fechas de registro.
3. When un veterinario consulta la ficha de un paciente, the system shall mostrar las alergias conocidas y las condiciones crónicas registradas del paciente.
4. When un veterinario consulta la ficha de un paciente, the system shall mostrar los datos del propietario asociado, incluyendo sus datos de contacto.
5. The system shall presentar la ficha del paciente como la fuente de verdad de identidad del animal para el veterinario antes de iniciar una consulta.

### Requisito 7: Consentimiento para el Tratamiento de Datos Personales
**Objetivo:** Como Recepcionista, quiero capturar y registrar el consentimiento explícito del propietario para el tratamiento de datos personales, para cumplir con la normativa local de protección de datos.

#### Criterios de Aceptación
1. When un propietario es registrado o editado, the system shall requerir el registro del consentimiento explícito del propietario para el tratamiento de sus datos personales.
2. If el propietario no otorga su consentimiento explícito, the system shall impedir el registro o la actualización de sus datos personales.
3. When el propietario otorga su consentimiento, the system shall almacenar la fecha y hora en que fue otorgado junto con el registro del propietario.
4. The system shall asociar el consentimiento otorgado a los datos personales del propietario como condición habilitante para su uso por los demás módulos del sistema.

### Requisito 8: Asistente de Configuración Inicial
**Objetivo:** Como Administrador, quiero ejecutar un asistente de configuración inicial en la primera ejecución del sistema, para crear la cuenta del administrador principal cuando no existen usuarios en la base de datos.

#### Criterios de Aceptación
1. When el sistema se ejecuta por primera vez y no existen usuarios en la base de datos, the system shall presentar el asistente de configuración inicial antes de permitir cualquier otra operación.
2. When el asistente de configuración inicial está activo, the system shall guiar al administrador en la creación de la cuenta del administrador principal del sistema.
3. When se crea la cuenta del administrador principal mediante el asistente, the system shall asignarle el rol de administrador.
4. If ya existe al menos un usuario en la base de datos, the system shall omitir el asistente de configuración inicial y permitir el acceso normal al sistema.
5. The system shall permitir la gestión de usuarios con roles diferenciados (veterinario, recepción, administrador) en el contexto del asistente de configuración inicial.
