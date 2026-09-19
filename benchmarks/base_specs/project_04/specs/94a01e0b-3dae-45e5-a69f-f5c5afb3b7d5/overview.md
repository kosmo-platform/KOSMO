# Overview: Gestión de Pacientes y Expediente Clínico Electrónico (HCE)

## 1. Problema y Objetivo

**Problema:** Los hospitales operan con sistemas aislados y registros fragmentados donde la información del paciente se dispersa entre historia clínica en papel, laboratorio, farmacia, admisión y facturación. Esta fragmentación genera retrabajo, pérdida de información, duplicidad de datos y demoras en la atención. El personal médico no cuenta con acceso rápido y centralizado al historial clínico completo del paciente, lo que compromete la calidad del diagnóstico y tratamiento. Además, no existe una fuente única y confiable de identidad del paciente que sirva como base para el resto de los procesos hospitalarios.

**Objetivo:** Establecer el registro único de pacientes y centralizar toda la información clínica (consultas, diagnósticos, órdenes médicas, resultados de laboratorio e imágenes) en un expediente electrónico accesible, seguro y auditable. Este módulo constituye la columna vertebral del sistema, ya que define la identidad única del paciente y el repositorio clínico central que todos los demás módulos consumirán. Busca reducir el tiempo de registro de pacientes de 20 minutos a menos de 5 minutos y eliminar la duplicidad de datos, garantizando que el personal médico acceda de inmediato al historial relevante desde cualquier punto de atención.

## 2. Usuarios Involucrados

- **Personal de Admisión**: Registra a los pacientes que llegan al hospital (incluidos los de urgencias sin cita previa), creando su expediente clínico digital de forma rápida y completa para que el médico tratante acceda de inmediato al historial relevante.
- **Personal Administrativo**: Gestiona los ingresos, altas y transferencias de pacientes entre servicios, actualizando en tiempo real el estado de ocupación y la ubicación del paciente dentro del hospital.
- **Personal Médico (Médicos)**: Consulta el historial clínico completo del paciente (consultas previas, diagnósticos, alergias, resultados de laboratorio) desde cualquier punto de atención para agilizar el diagnóstico y el tratamiento. Genera órdenes médicas digitales que quedan registradas en el expediente.
- **Personal de Enfermería**: Visualiza y ejecuta las órdenes médicas digitales generadas por los médicos, registrando su cumplimiento en el expediente del paciente.
- **Administrador Principal del Hospital**: Configura inicialmente el sistema mediante el asistente de primer uso (Setup Wizard), creando la cuenta de administrador principal cuando el sistema se ejecuta por primera vez sin usuarios en la base de datos.

## 3. Alcance (Scope)

### Dentro del Alcance (In)
- Registro único de pacientes con captura de datos demográficos, de contacto y de identificación.
- Generación automática de expediente clínico electrónico al momento del registro del paciente.
- Gestión de ingresos, altas y transferencias de pacientes entre servicios hospitalarios, con actualización en tiempo real del estado de ocupación y ubicación.
- Registro y consulta de consultas médicas, diagnósticos, alergias y antecedentes clínicos en el expediente.
- Generación y gestión de órdenes médicas digitales (estudios de laboratorio, imágenes, medicamentos) registradas en el expediente y visibles para enfermería y otros servicios.
- Centralización de resultados de laboratorio e imágenes en el expediente del paciente.
- Búsqueda y consulta del historial clínico completo desde cualquier punto de atención.
- Registro de auditoría (trazabilidad) de accesos y modificaciones al expediente clínico.
- Control de acceso basado en roles y permisos para garantizar la seguridad y confidencialidad de los datos clínicos.
- Asistente de configuración inicial (Setup Wizard) que detecta la primera ejecución del sistema (sin usuarios en la base de datos) y guía la creación de la cuenta del administrador principal del hospital.

### Fuera del Alcance (Out)
- Agendamiento de citas médicas, quirófanos y camas hospitalarias (módulo separado: Agendamiento de Citas y Gestión de Recursos Hospitalarios).
- Gestión de inventario de farmacia e insumos médicos (módulo separado: Control de Farmacia e Inventario de Insumos Médicos).
- Facturación de servicios y generación de cuentas médicas (módulo separado: Facturación y Cuentas Médicas).
- Panel de indicadores y reportes gerenciales en tiempo real (módulo separado: Panel de Indicadores y Reportes Gerenciales).
- Telemedicina y consultas virtuales en tiempo real.
- Integración con dispositivos IoT de monitoreo remoto de pacientes.
- Inteligencia artificial para diagnóstico asistido.
- Aplicación móvil nativa para pacientes (solo versión web responsiva en esta fase).
- Módulo de recursos humanos y nómina del personal hospitalario.
- Migración de datos desde sistemas legacy o registros en papel (se gestiona como proceso de implementación, no como funcionalidad del módulo).

## 4. Dependencias y Restricciones

- **Upstream**: Ninguna. Este es un módulo fundacional.

**Restricciones:**
- Cumplimiento obligatorio de la normativa de protección de datos de salud (Ley de Datos Personales y regulaciones sanitarias locales como HIPAA o equivalente regional).
- El sistema debe garantizar una disponibilidad del 99.5% dado el carácter crítico de las operaciones hospitalarias.
- El despliegue debe realizarse sin interrumpir las operaciones críticas del hospital, requiriendo una estrategia de implementación por fases.
- El registro de un paciente en urgencias debe completarse en menos de 5 minutos.
- El acceso al expediente clínico debe ser posible desde cualquier punto de atención (computadoras o tablets en red hospitalaria).
