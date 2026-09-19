# Roadmap: Supermercado

## 1. Visión y Estrategia de Arquitectura

Supermercado se concibe como un **Monolito Modular** centrado en el dominio de retail de alimentos, donde cada módulo representa una capacidad de negocio autónoma y desplegable de forma independiente dentro de una misma aplicación unificada. Esta estrategia permite que el producto escale desde una operación básica de caja e inventario hasta una suite completa de gestión, sin la complejidad operativa ni el costo de una arquitectura distribuida.

La descomposición funcional sigue el principio de **rebanadas verticales (Vertical Slicing)**: cada módulo encapsula su propia interfaz de usuario, lógica de negocio y persistencia de datos, garantizando autonomía funcional y evolución independiente. El acoplamiento entre módulos se gestiona mediante **contratos de dominio explícitos** (eventos de negocio y servicios compartidos), nunca mediante acceso directo a datos internos de otro módulo.

El **orden de construcción** sigue un grafo acíclico dirigido (DAG) donde cada módulo se apoya únicamente en capacidades ya establecidas:
1. **Núcleo de Identidad y Acceso** sienta las bases de seguridad y personalización.
2. **Catálogo e Inventario** establece la fuente de verdad de productos y stock.
3. **Punto de Venta (POS)** consume el catálogo para ejecutar transacciones.
4. **Compras y Proveedores** se alimenta del inventario para automatizar reposición.
5. **Panel de Control y Analítica** agrega datos de todos los módulos operativos para la toma de decisiones.

Esta arquitectura asegura que un supermercado pueda iniciar operaciones con los módulos 1-3 y progresivamente habilitar compras automatizadas e inteligencia de negocio, sin migraciones traumáticas ni duplicación de lógica.

---

## 2. Módulos (Specs)

### 1. Núcleo de Identidad y Acceso

- **Tipo de Módulo:** `core_foundation`
- **Propósito:** Establecer la base segura del sistema gestionando la autenticación, autorización y personalización por rol (administrador, cajero, bodeguero). Define los permisos granulares que protegen la integridad de precios, inventario y reportes financieros. Este módulo es prerrequisito para cualquier operación en la plataforma.
- **Interacciones de Usuario (Alto Nivel):**
  - Primer Uso (Setup Wizard): El sistema debe detectar si es la primera ejecución (sin usuarios en la base de datos) y presentar un asistente de configuración inicial para crear la cuenta del administrador principal.
  - El Gerente crea cuentas para cajeros y bodegueros asignando roles específicos que limitan su acceso a funciones sensibles como modificación de precios o eliminación de registros.
  - El Cajero inicia sesión en el POS con credenciales propias para que cada transacción quede asociada a su responsable.
  - El Administrador configura políticas de seguridad (longitud de contraseña, bloqueo por intentos fallidos) para cumplir con regulaciones de protección de datos.
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. Catálogo e Inventario

- **Tipo de Módulo:** `core_foundation`
- **Propósito:** Gestionar el catálogo maestro de productos con códigos de barras, precios de venta, costo y múltiples unidades de medida (unidad, kilo, litro). Controla el stock en tiempo real con trazabilidad por lotes y fechas de vencimiento, alertas de stock mínimo y ajustes por merma. Es la fuente de verdad para todos los demás módulos operativos.
- **Interacciones de Usuario (Alto Nivel):**
  - El Encargado de Bodega registra un nuevo producto con su código de barras, precio de venta, costo y unidad de medida (kilo, unidad, litro) para incorporarlo al catálogo.
  - El Encargado de Bodega realiza un conteo cíclico en tablet y ajusta las diferencias, registrando las pérdidas como merma con su causa para análisis posterior.
  - El Gerente configura puntos de reorden por producto y recibe alertas automáticas cuando un artículo de alta rotación (ej. lácteos) está por alcanzar su stock mínimo.
  - El Encargado de Bodega registra la recepción de mercancía con lotes y fechas de vencimiento para priorizar la venta de productos próximos a expirar.
- **Dependencias:**
  - **Núcleo de Identidad y Acceso**: Requiere autenticación y roles para garantizar que solo el bodeguero autorizado pueda modificar inventario y solo el administrador pueda cambiar precios.

### 3. Punto de Venta (POS)

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Ejecutar el proceso de cobro en caja con una interfaz táctil rápida e intuitiva. Descuenta automáticamente el stock al confirmar la venta, admite múltiples métodos de pago (efectivo, tarjeta, transferencia) y gestiona devoluciones que generan ajustes de inventario y registro de merma.
- **Interacciones de Usuario (Alto Nivel):**
  - El Cajero escanea o busca productos por nombre/categoría y visualiza el ticket acumulado con precios y total en tiempo real.
  - El Cajero procesa el cobro seleccionando el método de pago (efectivo, tarjeta, transferencia) y el sistema descuenta automáticamente el stock vendido.
  - El Cajero procesa la devolución de un producto perecedero en mal estado, lo que genera automáticamente un ajuste de inventario y registra la pérdida como merma.
  - El Cajero aplica un descuento autorizado (por ejemplo, por producto próximo a vencer) y el sistema valida que el usuario tenga permisos para realizar esa modificación.
- **Dependencias:**
  - **Núcleo de Identidad y Acceso**: Requiere autenticación del cajero para registrar cada transacción a su responsable y validar permisos para descuentos o anulaciones.
  - **Catálogo e Inventario**: Requiere consultar precios vigentes y stock disponible, así como descontar inventario en tiempo real al confirmar cada venta o devolución.

### 4. Compras y Proveedores

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Digitalizar el ciclo de abastecimiento: gestión de proveedores con historial de precios, generación automática de órdenes de compra basadas en puntos de reorden, recepción de mercancía con verificación contra orden y control de cuentas por pagar.
- **Interacciones de Usuario (Alto Nivel):**
  - El Gerente revisa las órdenes de compra sugeridas generadas automáticamente cuando un producto alcanza su stock mínimo y las envía al proveedor habitual.
  - El Encargado de Bodega recibe un pedido del proveedor en tablet, verifica el conteo físico contra la orden de compra y registra diferencias de cantidad o precio antes de confirmar la recepción.
  - El Administrador consulta el historial de precios por proveedor para negociar mejores condiciones de compra.
  - El Administrador registra las cuentas por pagar a proveedores y consulta el estado de las obligaciones pendientes.
- **Dependencias:**
  - **Núcleo de Identidad y Acceso**: Requiere roles para distinguir entre quien genera órdenes (gerente), quien recibe mercancía (bodeguero) y quien gestiona pagos (administrador).
  - **Catálogo e Inventario**: Requiere los niveles de stock y puntos de reorden para sugerir cantidades de compra, y actualiza el inventario al confirmar la recepción.

### 5. Panel de Control y Analítica

- **Tipo de Módulo:** `reporting_analytics`
- **Propósito:** Proveer visibilidad en tiempo real del negocio mediante indicadores clave: ventas por hora, ticket promedio, productos más vendidos, margen de contribución por categoría y evolución de merma. Consolida datos operativos para la toma de decisiones informada.
- **Interacciones de Usuario (Alto Nivel):**
  - El Gerente consulta el dashboard de ventas del día con métricas de ticket promedio, productos más vendidos y ventas por hora para ajustar dotación de cajas.
  - El Gerente analiza el margen de contribución por categoría para decidir ajustes de precios o promociones.
  - El Administrador genera un reporte de merma por causa y por producto para identificar oportunidades de reducción de pérdidas.
  - El Gerente exporta un reporte consolidado de ventas por categoría y márgenes para compartirlo con su contador externo.
- **Dependencias:**
  - **Núcleo de Identidad y Acceso**: Requiere que solo usuarios con rol de gerente o administrador puedan acceder a métricas financieras sensibles.
  - **Catálogo e Inventario**: Requiere datos de costos, precios y ajustes por merma para calcular márgenes y pérdidas.
  - **Punto de Venta (POS)**: Requiere las transacciones de venta y devolución para agregar métricas de ingresos, ticket promedio y productos vendidos.
  - **Compras y Proveedores**: Requiere datos de compras y cuentas por pagar para calcular rentabilidad neta y proyecciones de flujo de caja.

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| Núcleo de Identidad y Acceso | Ninguno | Fundacional | Punto de entrada: establece seguridad, roles y personalización sin depender de otros módulos |
| Catálogo e Inventario | Núcleo de Identidad y Acceso | Fuerte | Requiere autenticación y roles para proteger la integridad de precios y stock |
| Punto de Venta (POS) | Núcleo de Identidad y Acceso, Catálogo e Inventario | Fuerte | Requiere catálogo de productos y stock para ejecutar ventas; necesita identidad para asociar transacciones a cajeros |
| Compras y Proveedores | Núcleo de Identidad y Acceso, Catálogo e Inventario | Fuerte | Requiere niveles de stock y puntos de reorden para sugerir compras; actualiza inventario al recibir mercancía |
| Panel de Control y Analítica | Núcleo de Identidad y Acceso, Catálogo e Inventario, Punto de Venta (POS), Compras y Proveedores | Débil (solo lectura) | Requiere datos consolidados de todos los módulos operativos para generar métricas y reportes; se construye al final por ser consumidor de información |