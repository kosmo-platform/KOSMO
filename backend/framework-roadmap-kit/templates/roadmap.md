# Roadmap: {{Nombre del Proyecto}}

## 1. Visión y Estrategia de Arquitectura
{{Explicación concisa de la estrategia de descomposición modular elegida para este producto. Cómo se estructuran los límites funcionales y el desarrollo incremental.}}

---

## 2. Módulos (Specs)

### 1. {{Nombre del Módulo 1}}
- **Tipo de Módulo:** {{core_foundation | feature_slice | integration_slice | reporting_analytics | support_administrative}}
- **Propósito:** {{Descripción clara de la responsabilidad única y valor de este módulo.}}
- **Interacciones de Usuario (Alto Nivel):**
  - {{Interacción 1: Descripción concreta basada en el dominio del proyecto}}
  - {{Interacción 2: ...}}
  - {{Interacción N: ...}}
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. {{Nombre del Módulo 2}}
- **Tipo de Módulo:** {{tipo}}
- **Propósito:** {{propósito}}
- **Interacciones de Usuario (Alto Nivel):**
  - {{Interacción 1: ...}}
  - {{Interacción 2: ...}}
- **Dependencias:**
  - **{{Nombre del Módulo 1}}**: {{Justificación técnica de por qué se requiere este módulo previo.}}

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| {{Módulo 1}} | Ninguno | Fundacional | Punto de entrada del sistema |
| {{Módulo 2}} | {{Módulo 1}} | Fuerte | Requiere las entidades de {{Módulo 1}} |

---

## 4. Límites de Dominio y Entidades de Datos

- **Dominio {{Nombre Dominio 1}}** (Propietario: `{{Nombre Módulo 1}}`):
  - Entidades principales: `{{Entidad A}}`, `{{Entidad B}}`
- **Dominio {{Nombre Dominio 2}}** (Propietario: `{{Nombre Módulo 2}}`):
  - Entidades principales: `{{Entidad C}}`

---

## 5. Evaluación de Riesgos Técnicos

| Módulo | Factor de Riesgo | Severidad | Estrategia de Mitigación |
|---|---|---|---|
| {{Módulo X}} | {{Riesgo específico}} | {{Baja / Media / Alta}} | {{Mitigación}} |
