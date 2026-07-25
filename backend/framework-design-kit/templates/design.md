# Documento de Diseño Full-Stack

> Este documento se genera en español cuando `spec.language` es `es`. Las referencias a requisitos conservan exactamente el identificador numérico de `requirements.md`, por ejemplo `2.1`.

## Resumen

- **Módulo**: `<spec-name>`
- **Versión del diseño**: `<version>`
- **Estado**: `draft | review_required | generated`
- **Valor entregado**: `<dos o tres oraciones>`

### Objetivos

- `<objetivo verificable>`

### No objetivos

- `<capacidad explícitamente excluida>`

## Compromisos de Frontera

### Este módulo posee

- `<capacidad, dato autoritativo o contrato>`

### Fuera de frontera

- `<capacidad adyacente que no se implementa>`

### Dependencias permitidas

- `<spec, servicio compartido o infraestructura>` — `<restricción>`

### Disparadores de revalidación

- `<cambio contractual que obligaría a revisar consumidores>`

## Arquitectura Full-Stack

```mermaid
graph LR
    Browser --> WebUI
    WebUI --> Api
    Api --> UseCase
    UseCase --> Repository
    Repository --> Database
```

| Capa | Elementos | Decisión y responsabilidad |
|---|---|---|
| Frontend | `<routes y componentes>` | `<responsabilidad>` |
| API / Backend | `<handlers y casos de uso>` | `<responsabilidad>` |
| Dominio | `<entidades y políticas>` | `<responsabilidad>` |
| Datos | `<tablas, repositorios y migraciones>` | `<responsabilidad>` |
| Operación | `<auth, logs, eventos o jobs>` | `<responsabilidad>` |

### Dirección de dependencias

`shared contracts → domain → application/use cases → infrastructure adapters → API handlers → web UI`

Ninguna capa puede importar una capa situada a su derecha. La UI consume contratos públicos; no accede directamente a repositorios ni a la base de datos.

## Experiencia Web

| Ruta | Usuario y objetivo | Componentes | Datos / acciones | Estados obligatorios | Requisitos |
|---|---|---|---|---|---|
| `<route>` | `<rol y meta>` | `<componentes>` | `<queries y mutations>` | loading, empty, error, success | `<1.1, 2.1>` |

### Flujo crítico

```mermaid
sequenceDiagram
    participant User
    participant Page
    participant API
    participant UseCase
    participant DB

    User->>Page: action
    Page->>API: request
    API->>UseCase: validated command
    UseCase->>DB: transaction
    DB-->>UseCase: result
    UseCase-->>API: outcome
    API-->>Page: typed response
    Page-->>User: success or actionable error
```

## Componentes y Contratos

| ID | Tipo | Responsabilidad | Entradas / Salidas | Dependencias | Requisitos |
|---|---|---|---|---|---|
| `<id>` | `page | ui_component | api_endpoint | use_case | repository | job` | `<una responsabilidad>` | `<contrato>` | `<ids>` | `<1.1>` |

### `<component-id>`

- **Responsabilidad**: `<qué hace y qué no hace>`
- **Precondiciones**: `<condiciones de entrada>`
- **Postcondiciones**: `<resultado observable>`
- **Invariantes**: `<reglas que nunca se violan>`
- **Fallos previstos**: `<código, causa, respuesta al usuario u operador>`

## API y Contratos Compartidos

| Operación | Método y ruta | Autorización | Entrada | Éxito | Errores |
|---|---|---|---|---|---|
| `<operation-id>` | `POST /api/...` | `<policy>` | `<schema>` | `<schema, status>` | `<code, status>` |

### Contratos de tipos

```typescript
type Result<T, E extends DomainError> =
  | { ok: true; value: T }
  | { ok: false; error: E };

interface CreateResourceInput {
  // Campos, validaciones y tipos concretos; nunca any.
}
```

## Modelo de Datos

### Modelo de dominio y relaciones

```mermaid
erDiagram
    PARENT ||--o{ CHILD : owns
```

| Entidad | Atributos e identificador | Relaciones | Invariantes | Propietario |
|---|---|---|---|---|
| `<entity>` | `<id, campos>` | `<relaciones>` | `<reglas>` | `<spec o servicio>` |

### Persistencia y evolución

- **Migraciones**: `<orden, compatibilidad hacia atrás y rollback>`.
- **Índices / restricciones**: `<índice y motivo>`.
- **Transacciones / consistencia**: `<límite transaccional>`.
- **Datos sensibles**: `<clasificación, retención y acceso>`.

## Seguridad, Errores y Observabilidad

| Área | Decisión | Validación |
|---|---|---|
| Autenticación | `<mecanismo o no aplica>` | `<prueba>` |
| Autorización | `<policy y punto de control>` | `<prueba>` |
| Validación | `<fronteras>` | `<prueba>` |
| Errores | `<envolvente y mapeo HTTP>` | `<prueba>` |
| Observabilidad | `<logs, métricas, trazas>` | `<prueba o alerta>` |

## Plan de Archivos

| Ruta | Crear / modificar | Responsabilidad única | Componente |
|---|---|---|---|
| `frontend/...` | crear | `<responsabilidad>` | `<component-id>` |
| `backend/...` | crear | `<responsabilidad>` | `<component-id>` |
| `shared/...` | crear | `<contrato compartido>` | `<component-id>` |

## Estructura de Directorios

```
<árbol visual de archivos y carpetas del módulo usando ├──, └──, │ con comentario de responsabilidad>
```

## Trazabilidad de Requisitos

| Requisito | Elementos frontend | Elementos backend / datos | Contratos / flujos | Pruebas |
|---|---|---|---|---|
| `1.1` | `<ids>` | `<ids>` | `<ids>` | `<test ids>` |

## Estrategia de Pruebas

| ID | Nivel | Comportamiento verificable | Elementos | Requisitos |
|---|---|---|---|---|
| `<test-id>` | unit | `<resultado>` | `<componentes>` | `<1.1>` |
| `<test-id>` | integration | `<contrato / transacción>` | `<componentes>` | `<1.1>` |
| `<test-id>` | e2e | `<recorrido usuario>` | `<ruta y API>` | `<1.1>` |

## Riesgos y Decisiones Pendientes

| Riesgo o pregunta | Impacto | Mitigación / decisión requerida | Bloquea |
|---|---|---|---|
| `<riesgo>` | `<alto medio bajo>` | `<acción>` | `<sí no>` |
