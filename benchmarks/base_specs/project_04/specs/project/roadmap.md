# Roadmap: Hospital

## 1. Visión y Estrategia de Arquitectura

Hospital se concibe como un **Monolito Modular** centrado en el dominio de la salud, donde cada módulo representa una capacidad de negocio autónoma y desacoplada, pero desplegada como una única unidad de software cohesiva. Esta estrategia permite que el hospital opere sobre un ecosistema unificado sin la complejidad operativa de múltiples servicios distribuidos, garantizando la disponibilidad crítica del 99.5% y la integridad transaccional de los datos clínicos.

La descomposición funcional se realiza mediante **rebanadas verticales de dominio**, donde cada módulo encapsula su propia interfaz de usuario, lógica de negocio y persistencia de datos. Los módulos se comunican a través de contratos internos bien definidos, lo que permite evolucionar cada capacidad de forma independiente sin afectar el resto del sistema. Esta arquitectura elimina la fragmentación de datos descrita en el problema, ya que todos los módulos comparten un núcleo de identidad de paciente único y consistente.

El **orden de construcción sigue un grafo acíclico dirigido (DAG)** que prioriza el expediente clínico como entidad fundacional. A partir de él, se construyen las capacidades de agendamiento, farmacia y facturación, que consumen los datos clínicos y administrativos del núcleo. Finalmente, el panel de indicadores agrega información de todos los módulos para ofrecer visibilidad ejecutiva en tiempo real. Esta secuencia incremental permite que el hospital comience a operar digitalmente desde las primeras fases, sin interrumpir sus operaciones críticas.

---

## 2. Módulos (Specs)

### 1. Gestión de Pacientes y Expediente Clínico Electrónico (HCE)

- **Tipo de Módulo:** `core_foundation`
- **Propósito:** Establecer el registro único de pacientes y centralizar toda la información clínica (consultas, diagnósticos, órdenes médicas, resultados de laboratorio e imágenes) en un expediente electrónico accesible, seguro y auditable. Este módulo es la columna vertebral del sistema, ya que todos los demás módulos consumen la identidad del paciente y su historial clínico.
- **Interacciones de Usuario (Alto Nivel):**
  - El personal de admisión registra a un paciente que llega a urgencias sin cita previa, creando su expediente clínico digital en menos de 5 minutos para que el médico tratante acceda de inmediato al historial relevante.
  - El personal administrativo gestiona ingresos, altas y transferencias de pacientes entre servicios, actualizando en tiempo real el estado de ocupación y la ubicación del paciente.
  - El médico consulta el historial clínico completo del paciente (consultas previas, diagnósticos, alergias, resultados de laboratorio) desde cualquier punto de atención para agilizar el diagnóstico y el tratamiento.
  - El médico genera órdenes médicas digitales (estudios de laboratorio, imágenes, medicamentos) que quedan registradas en el expediente y son visibles para enfermería y otros servicios.
  - Primer Uso (Setup Wizard): El sistema detecta si es la primera ejecución (sin usuarios en la base de datos) y presenta un asistente de configuración inicial para crear la cuenta del administrador principal del hospital.
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. Agendamiento de Citas y Gestión de Recursos Hospitalarios

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Gestionar la programación de citas médicas, procedimientos quirúrgicos y asignación de camas hospitalarias, con alertas automáticas de disponibilidad y detección de conflictos de agenda. Este módulo optimiza la utilización de recursos críticos (consultorios, quirófanos, camas) y reduce los tiempos de espera de los pacientes.
- **Interacciones de Usuario (Alto Nivel):**
  - El personal administrativo agenda citas médicas para pacientes ambulatorios, verificando disponibilidad del médico y del consultorio en tiempo real.
  - El médico consulta la disponibilidad de quirófanos y camas en tiempo real para programar una cirugía, asignando los recursos necesarios sin conflictos de agenda.
  - El personal de enfermería visualiza el calendario de ocupación de camas por servicio y gestiona las altas para liberar camas de manera oportuna.
  - El sistema envía alertas automáticas al personal cuando se detecta un conflicto de agenda (doble reserva de quirófano, médico con citas superpuestas) o cuando un recurso crítico alcanza su capacidad máxima.
- **Dependencias:**
  - **Gestión de Pacientes y Expediente Clínico Electrónico (HCE)**: Requiere la identidad del paciente y su historial clínico para asociar citas y procedimientos al expediente correcto, así como para que el médico acceda al contexto clínico antes de la consulta o cirugía.

### 3. Control de Farmacia e Inventario de Insumos Médicos

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Gestionar el stock de medicamentos e insumos médicos en almacén y puntos de dispensación, con alertas de caducidad, puntos de reorden y generación automática de órdenes de compra. Este módulo garantiza la disponibilidad de insumos críticos y reduce pérdidas por vencimiento o desabastecimiento.
- **Interacciones de Usuario (Alto Nivel):**
  - El personal de farmacia registra entradas de inventario (compras, donaciones) y salidas (dispensación a pacientes, consumo interno), manteniendo un stock actualizado en tiempo real.
  - El sistema detecta cuando un medicamento crítico alcanza el punto de reorden y genera automáticamente una orden de compra, notificando al personal de almacén para evitar desabastecimientos.
  - El personal de almacén recibe alertas de proximidad de caducidad de lotes de medicamentos e insumos para gestionar su rotación o baja oportuna.
  - El farmacéutico valida la dispensación de medicamentos asociados a órdenes médicas del expediente clínico, verificando interacciones y dosis antes de la entrega.
- **Dependencias:**
  - **Gestión de Pacientes y Expediente Clínico Electrónico (HCE)**: Requiere las órdenes médicas digitales para validar la dispensación de medicamentos y asociar el consumo de insumos al expediente del paciente.
  - **Agendamiento de Citas y Gestión de Recursos Hospitalarios**: Requiere la programación de procedimientos para anticipar la demanda de insumos específicos (ej. kits quirúrgicos) y ajustar los niveles de inventario.

### 4. Facturación y Cuentas Médicas

- **Tipo de Módulo:** `integration_slice`
- **Propósito:** Generar automáticamente facturas y cuentas médicas a partir de los servicios prestados (consultas, procedimientos, medicamentos, estancia hospitalaria), integrando la facturación con aseguradoras y gestionando el seguimiento de pagos pendientes. Este módulo elimina los errores de facturación manual y acelera el ciclo de ingresos del hospital.
- **Interacciones de Usuario (Alto Nivel):**
  - El personal de facturación genera automáticamente la cuenta médica del paciente al momento del alta, consolidando todos los servicios consumidos (honorarios médicos, medicamentos, estudios, estancia) desde su expediente.
  - El personal administrativo envía electrónicamente las reclamaciones a las aseguradoras desde la plataforma, integrando los códigos de procedimientos y diagnósticos del expediente clínico.
  - El personal de cobranza consulta el estado de cuentas pendientes por paciente y aseguradora, priorizando el seguimiento de pagos vencidos.
  - El paciente (o su familiar) visualiza el desglose detallado de su cuenta médica y realiza el pago de su deducible o copago directamente en el área de admisión.
- **Dependencias:**
  - **Gestión de Pacientes y Expediente Clínico Electrónico (HCE)**: Requiere el registro de servicios médicos y diagnósticos del expediente para generar facturas precisas con los códigos clínicos correctos.
  - **Agendamiento de Citas y Gestión de Recursos Hospitalarios**: Requiere el registro de citas, procedimientos y días de estancia para calcular los cargos por uso de recursos.
  - **Control de Farmacia e Inventario de Insumos Médicos**: Requiere el registro de medicamentos e insumos dispensados al paciente para incluirlos en la cuenta médica con precios actualizados.

### 5. Panel de Indicadores y Reportes Gerenciales en Tiempo Real

- **Tipo de Módulo:** `reporting_analytics`
- **Propósito:** Proporcionar a directivos y administradores hospitalarios un dashboard ejecutivo con métricas operativas, financieras y de calidad en tiempo real (ocupación de camas, tiempos de espera, ingresos, satisfacción del paciente). Este módulo consolida datos de todos los módulos operativos para apoyar la toma de decisiones estratégicas.
- **Interacciones de Usuario (Alto Nivel):**
  - El director médico visualiza en tiempo real la ocupación de camas por servicio, los tiempos de espera en urgencias y la productividad de los médicos para detectar cuellos de botella operativos.
  - El administrador financiero consulta los ingresos generados por servicio, el estado de cuentas por cobrar a aseguradoras y la morosidad de pacientes para evaluar la salud financiera del hospital.
  - El gerente de calidad monitorea indicadores de satisfacción del paciente (encuestas post-alta) y tasas de reingreso para identificar oportunidades de mejora en la experiencia de atención.
  - El directivo genera reportes comparativos mensuales de indicadores clave (admisión, ocupación, facturación) para presentar en juntas del consejo directivo.
- **Dependencias:**
  - **Gestión de Pacientes y Expediente Clínico Electrónico (HCE)**: Requiere los datos de ingresos, altas y diagnósticos para calcular métricas de ocupación y productividad clínica.
  - **Agendamiento de Citas y Gestión de Recursos Hospitalarios**: Requiere los datos de citas, quirófanos y camas para medir tiempos de espera y utilización de recursos.
  - **Control de Farmacia e Inventario de Insumos Médicos**: Requiere los datos de rotación de inventario y niveles de stock para monitorear la eficiencia de la cadena de suministro.
  - **Facturación y Cuentas Médicas**: Requiere los datos financieros de facturación y cobranza para calcular ingresos, cuentas por cobrar y morosidad.

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| Gestión de Pacientes y Expediente Clínico Electrónico (HCE) | Ninguno | Fundacional | Punto de entrada: establece la identidad única del paciente y el repositorio clínico central que todos los demás módulos consumen. Sin este módulo, no existe una fuente de verdad clínica. |
| Agendamiento de Citas y Gestión de Recursos Hospitalarios | Gestión de Pacientes y Expediente Clínico Electrónico (HCE) | Fuerte | Requiere la identidad del paciente y su historial clínico para asociar citas y procedimientos al expediente correcto. La programación de recursos depende de conocer quién es el paciente y su contexto clínico. |
| Control de Farmacia e Inventario de Insumos Médicos | Gestión de Pacientes y Expediente Clínico Electrónico (HCE); Agendamiento de Citas y Gestión de Recursos Hospitalarios | Fuerte | Requiere las órdenes médicas digitales del expediente para validar dispensaciones y la programación de procedimientos para anticipar demanda de insumos. La farmacia opera como respuesta a las necesidades clínicas y quirúrgicas planificadas. |
| Facturación y Cuentas Médicas | Gestión de Pacientes y Expediente Clínico Electrónico (HCE); Agendamiento de Citas y Gestión de Recursos Hospitalarios; Control de Farmacia e Inventario de Insumos Médicos | Fuerte | Requiere el registro de servicios clínicos, uso de recursos y dispensación de medicamentos para generar facturas precisas. La facturación es la consolidación financiera de todas las actividades clínicas y administrativas previas. |
| Panel de Indicadores y Reportes Gerenciales en Tiempo Real | Gestión de Pacientes y Expediente Clínico Electrónico (HCE); Agendamiento de Citas y Gestión de Recursos Hospitalarios; Control de Farmacia e Inventario de Insumos Médicos; Facturación y Cuentas Médicas | Débil (Solo lectura) | Requiere datos consolidados de todos los módulos operativos para calcular métricas gerenciales. Se construye al final porque agrega información de los módulos ya estabilizados, sin modificar su comportamiento. Su acoplamiento es débil ya que solo lee datos agregados. |