# Overview: Gestión de Pacientes y Propietarios

## 1. Problema y Objetivo

Las clínicas veterinarias de pequeña y mediana escala operan con expedientes en papel y registros dispersos de sus pacientes (mascotas) y propietarios, lo que provoca pérdida de información clínica, doble registro de datos y dificultad para identificar correctamente a cada animal y su tutor legal. Sin una fuente única y confiable de identidad de pacientes y propietarios, ningún otro proceso de la clínica —agendar citas, documentar consultas, facturar servicios o generar reportes— puede operar de forma consistente.

El objetivo de este módulo es establecer el **registro maestro de pacientes (mascotas) y sus propietarios**, capturando datos demográficos, de especie, raza, peso y contacto, junto con el consentimiento explícito para el tratamiento de datos personales. Este módulo es la **fuente de verdad** para la identidad de cada animal y su tutor legal, y provee las entidades base (paciente, propietario, especie) que todos los demás módulos del sistema referencian. Adicionalmente, incluye un **asistente de configuración inicial** que se presenta en la primera ejecución del sistema (cuando no existen usuarios en la base de datos) para crear la cuenta del administrador principal.

## 2. Usuarios Involucrados

- **Recepcionista**: Registra nuevos pacientes (mascotas) capturando especie, raza, edad, peso, datos del propietario y consentimiento de tratamiento de datos personales. También busca pacientes existentes por nombre, chip o nombre del propietario para verificar si ya tienen expediente en la clínica y evitar duplicidades.
- **Administrador**: Edita los datos de contacto del propietario o la información demográfica del paciente cuando cambian (ej. cambio de domicilio, peso actualizado). Es el rol que ejecuta el asistente de configuración inicial en la primera ejecución del sistema.
- **Veterinario**: Consulta la ficha completa de un paciente con su historial de peso, alergias conocidas y condiciones crónicas antes de iniciar una consulta, para tomar decisiones informadas durante la atención.

## 3. Alcance (Scope)

### Dentro del Alcance (In)
- Registro de nuevos pacientes (mascotas) con datos de especie, raza, edad, peso, sexo, color y datos de identificación (chip, microchip, tatuaje).
- Registro y gestión de propietarios (tutores legales) con datos demográficos y de contacto (nombre, documento de identidad, teléfono, correo electrónico, dirección).
- Asociación de uno o más pacientes a un propietario, y gestión de la relación propietario-paciente.
- Búsqueda de pacientes existentes por nombre, chip o nombre del propietario para verificar existencia previa y evitar duplicidades.
- Edición de datos de contacto del propietario y datos demográficos del paciente (incluyendo actualización de peso).
- Visualización de la ficha completa del paciente con historial de peso, alergias conocidas y condiciones crónicas.
- Captura y registro del consentimiento explícito del propietario para el tratamiento de datos personales, conforme a la normativa local de protección de datos.
- Asistente de configuración inicial que se activa en la primera ejecución (sin usuarios en la base de datos) para crear la cuenta del administrador principal.
- Gestión de usuarios con roles diferenciados (veterinario, recepción, administrador) en el contexto del asistente inicial.

### Fuera del Alcance (Out)
- Registro de citas o agenda (cubierto por el módulo Agenda Inteligente de Citas).
- Documentación de consultas, diagnósticos, vacunas o tratamientos (cubierto por el módulo Expediente Clínico Digital).
- Gestión de inventario, medicamentos o insumos (cubierto por el módulo Control de Inventario y Farmacia).
- Facturación, pagos o cuentas por cobrar (cubierto por el módulo Facturación y Gestión Financiera).
- Reportes gerenciales o analítica de datos (cubierto por el módulo Reportes y Analítica).
- Aplicación móvil para clientes (dueños de mascotas) en la primera versión.
- Portal de autoservicio para que los propietarios actualicen sus propios datos.
- Gestión de múltiples sucursales o franquicias.

## 4. Dependencias y Restricciones

- **Upstream**: Ninguna. Este es un módulo fundacional.
