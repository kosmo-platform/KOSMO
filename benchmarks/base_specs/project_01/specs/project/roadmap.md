# Roadmap: Veterinaria

## 1. Visión y Estrategia de Arquitectura

Veterinaria se concibe como un **Monolito Modular** organizado en torno al ciclo de vida completo del paciente animal dentro de una clínica veterinaria. En lugar de construir una aplicación monolítica indiferenciada, la estrategia descompone el sistema en **rebanadas verticales de dominio** —cada una con su propia interfaz de usuario, lógica de negocio y persistencia— que evolucionan de forma incremental y autónoma.

La descomposición funcional sigue el flujo natural de operación de una clínica: primero se establece la **base de datos maestra de pacientes y propietarios** (el corazón del sistema), sobre la cual se construye la **agenda de citas** que orquesta la operación diaria. El **expediente clínico** se apoya en ambos módulos para documentar cada atención médica, y a partir de la actividad clínica se derivan los módulos de **inventario y facturación**, que cierran el ciclo administrativo-financiero. Finalmente, el módulo de **reportes y analítica** consolida la información de todos los módulos anteriores para la toma de decisiones gerenciales.

Cada módulo es autónomo en su lógica interna pero expone contratos claros de integración con los demás, permitiendo que el equipo de desarrollo avance en paralelo sin acoplamientos frágiles. El primer módulo (Gestión de Pacientes) es el **fundacional**: no depende de ningún otro y establece las entidades primarias (paciente, propietario, especie) que el resto del sistema referenciará. Los módulos subsiguientes se construyen en orden incremental, formando un **grafo acíclico** donde cada módulo solo depende de módulos ya definidos.

Esta estrategia permite entregar valor funcional desde las primeras iteraciones (registro de pacientes y citas), mantiene la coherencia de datos al compartir un núcleo de persistencia común, y facilita el mantenimiento evolutivo al aislar los cambios por dominio de negocio.

---

## 2. Módulos (Specs)

### 1. Gestión de Pacientes y Propietarios

- **Tipo de Módulo:** `core_foundation`
- **Propósito:** Establecer el registro maestro de pacientes (mascotas) y sus propietarios, con todos los datos demográficos, de especie, raza y contacto necesarios para operar la clínica. Este módulo es la fuente de verdad para la identidad de cada animal y su tutor legal, y provee las entidades base que todos los demás módulos referencian.
- **Interacciones de Usuario (Alto Nivel):**
  - El recepcionista registra un nuevo paciente (mascota) capturando especie, raza, edad, peso, datos del propietario y consentimiento de tratamiento de datos personales.
  - El recepcionista busca un paciente existente por nombre, chip, o nombre del propietario para verificar si ya tiene expediente en la clínica.
  - El administrador edita los datos de contacto del propietario o la información demográfica del paciente cuando cambian (ej. cambio de domicilio, peso actualizado).
  - El veterinario consulta la ficha completa de un paciente con su historial de peso, alergias conocidas y condiciones crónicas antes de iniciar una consulta.
  - El sistema detecta si es la primera ejecución (sin usuarios en la base de datos) y presenta un asistente de configuración inicial para crear la cuenta del administrador principal.
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. Agenda Inteligente de Citas

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Gestionar la programación de citas médicas por profesional y consultorio, con control de disponibilidad de horarios, detección de conflictos y recordatorios automáticos a los propietarios para reducir las citas perdidas.
- **Interacciones de Usuario (Alto Nivel):**
  - El recepcionista consulta la disponibilidad del veterinario en la agenda digital por día, semana o mes y registra una nueva cita vinculada al expediente del paciente.
  - El recepcionista reprograma o cancela una cita existente, lo que libera el horario y dispara una notificación automática al propietario.
  - El veterinario visualiza su lista de citas del día con el motivo de consulta y el historial resumido del paciente para preparar la atención.
  - El sistema envía recordatorios automáticos (correo o WhatsApp) a los propietarios 24 horas antes de la cita confirmada.
  - El administrador configura los horarios de atención por profesional, duración estándar de cada tipo de consulta y días no laborables.
- **Dependencias:**
  - **Gestión de Pacientes y Propietarios**: Cada cita debe asociarse a un paciente y propietario ya registrados en el sistema; sin el expediente base no es posible agendar ni evitar duplicidades.

### 3. Expediente Clínico Digital

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Documentar el historial médico completo de cada paciente, incluyendo consultas, diagnósticos, vacunas, desparasitaciones, cirugías, alergias y tratamientos activos, con alertas de seguimiento para casos crónicos.
- **Interacciones de Usuario (Alto Nivel):**
  - El veterinario inicia una consulta desde la agenda, registra signos vitales, síntomas observados y diagnóstico preliminar en el expediente del paciente.
  - El veterinario prescribe un tratamiento (medicamento, dosis, frecuencia, duración) que queda registrado en el expediente y genera automáticamente el consumo de inventario.
  - El veterinario registra la aplicación de vacunas o desparasitantes y el sistema calcula automáticamente la fecha de próxima dosis según el esquema del fabricante.
  - El veterinario consulta el historial cronológico del paciente (consultas previas, cirugías, alergias, reacciones adversas) para tomar decisiones informadas.
  - El sistema genera alertas de seguimiento para pacientes con tratamientos activos o vacunas próximas a vencer.
- **Dependencias:**
  - **Gestión de Pacientes y Propietarios**: El expediente se construye sobre la ficha del paciente registrado; sin la entidad paciente no existe expediente.
  - **Agenda Inteligente de Citas**: Las consultas médicas se originan desde citas agendadas; el expediente referencia la cita que dio origen a la atención para mantener trazabilidad.

### 4. Control de Inventario y Farmacia

- **Tipo de Módulo:** `integration_slice`
- **Propósito:** Administrar el stock de medicamentos, vacunas e insumos médicos con control de lotes, fechas de caducidad, stock mínimo y proveedores, integrado con el expediente clínico para el descuento automático de existencias.
- **Interacciones de Usuario (Alto Nivel):**
  - El administrador registra un nuevo producto (medicamento, vacuna o insumo) con datos de proveedor, presentación, stock inicial, stock mínimo y precio de venta.
  - El veterinario o recepcionista registra la entrada de mercancía con número de lote y fecha de caducidad al recibir un pedido del proveedor.
  - El sistema descuenta automáticamente del inventario los medicamentos prescritos en una consulta o los productos vendidos en mostrador.
  - El administrador recibe alertas automáticas cuando un producto alcanza su stock mínimo o cuando se acerca la fecha de caducidad de un lote.
  - El recepcionista consulta disponibilidad de un medicamento específico y su precio antes de facturar una venta directa.
- **Dependencias:**
  - **Gestión de Pacientes y Propietarios**: Las ventas de mostrador se asocian al propietario que compra; el inventario no requiere pacientes pero sí la identidad del comprador para facturación.
  - **Expediente Clínico Digital**: Las prescripciones médicas generan el consumo automático de inventario; sin la receta electrónica no existe el vínculo clínica-farmacia.

### 5. Facturación y Gestión Financiera

- **Tipo de Módulo:** `integration_slice`
- **Propósito:** Emitir facturas y recibos por servicios veterinarios (consultas, procedimientos, hospitalización) y productos (medicamentos, alimentos), registrar pagos en múltiples modalidades y controlar cuentas por cobrar.
- **Interacciones de Usuario (Alto Nivel):**
  - El recepcionista genera una factura al finalizar una consulta, incluyendo automáticamente el valor de la consulta, los procedimientos realizados y los medicamentos consumidos.
  - El recepcionista registra el pago del cliente en efectivo, tarjeta débito/crédito o transferencia, y emite el recibo correspondiente.
  - El administrador consulta el estado de cuentas por cobrar de clientes que pagan a crédito y registra abonos parciales.
  - El recepcionista emite una factura por venta directa de productos en mostrador sin consulta médica asociada.
  - El administrador revisa el resumen financiero del día (ingresos por servicio, por producto, por modalidad de pago) al cierre de caja.
- **Dependencias:**
  - **Gestión de Pacientes y Propietarios**: Toda factura debe identificar al propietario responsable del pago.
  - **Agenda Inteligente de Citas**: Las consultas facturadas se originan de citas atendidas; la factura referencia la cita para trazabilidad del servicio.
  - **Expediente Clínico Digital**: Los procedimientos y medicamentos prescritos durante la consulta se trasladan automáticamente a la factura.
  - **Control de Inventario y Farmacia**: Los productos vendidos se descuentan del inventario y su precio se toma del catálogo de productos.

### 6. Reportes y Analítica

- **Tipo de Módulo:** `reporting_analytics`
- **Propósito:** Proveer un tablero gerencial con indicadores clave de operación, salud animal y desempeño financiero para la toma de decisiones basada en datos.
- **Interacciones de Usuario (Alto Nivel):**
  - El administrador visualiza el tablero principal con métricas de consultas diarias, ingresos del mes, pacientes activos y citas programadas.
  - El administrador genera un reporte de ingresos filtrado por período, tipo de servicio o veterinario responsable.
  - El administrador consulta el reporte de rotación de inventario para identificar productos de mayor salida y optimizar pedidos a proveedores.
  - El veterinario jefe revisa el reporte de vacunas próximas a vencer para planear campañas de refuerzo con pacientes activos.
  - El administrador exporta los reportes en formato compatible con hojas de cálculo para análisis adicional o presentación a socios.
- **Dependencias:**
  - **Gestión de Pacientes y Propietarios**: Las métricas de pacientes activos y nuevos registros provienen del módulo base.
  - **Agenda Inteligente de Citas**: Los indicadores de citas programadas, canceladas y tasa de no-show se calculan sobre los datos de la agenda.
  - **Expediente Clínico Digital**: Los reportes de vacunas próximas a vencer y consultas por diagnóstico se derivan del expediente.
  - **Control de Inventario y Farmacia**: La rotación de inventario y alertas de stock se calculan sobre los movimientos del módulo de inventario.
  - **Facturación y Gestión Financiera**: Los reportes de ingresos y cuentas por cobrar se alimentan exclusivamente de los datos de facturación.

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| Gestión de Pacientes y Propietarios | Ninguno | Fundacional | Punto de entrada: establece las entidades maestras (paciente, propietario) que todo el sistema referencia. Sin pacientes registrados no es posible agendar, atender, facturar ni reportar. |
| Agenda Inteligente de Citas | Gestión de Pacientes y Propietarios | Fuerte | Requiere la existencia del paciente y propietario para vincular cada cita al expediente correcto y evitar duplicidades. |
| Expediente Clínico Digital | Gestión de Pacientes y Propietarios, Agenda Inteligente de Citas | Fuerte | Requiere el paciente registrado como base del historial y la cita agendada como origen de la consulta médica documentada. |
| Control de Inventario y Farmacia | Gestión de Pacientes y Propietarios, Expediente Clínico Digital | Medio | Requiere el vínculo con el expediente para el descuento automático por prescripción médica y con el propietario para ventas directas en mostrador. |
| Facturación y Gestión Financiera | Gestión de Pacientes y Propietarios, Agenda Inteligente de Citas, Expediente Clínico Digital, Control de Inventario y Farmacia | Fuerte | Requiere los datos de la consulta (servicios), los productos consumidos (inventario) y la identidad del propietario para emitir la factura correcta. |
| Reportes y Analítica | Gestión de Pacientes y Propietarios, Agenda Inteligente de Citas, Expediente Clínico Digital, Control de Inventario y Farmacia, Facturación y Gestión Financiera | Débil (solo lectura) | Requiere datos consolidados de todos los módulos anteriores para calcular indicadores; se construye al final cuando los datos históricos comienzan a acumularse. |