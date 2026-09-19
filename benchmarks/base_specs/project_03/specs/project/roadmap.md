# Roadmap: Ferretería

## 1. Visión y Estrategia de Arquitectura

Ferretería se concibe como un **Monolito Modular** especializado en el dominio de negocio de una ferretería tradicional. La estrategia arquitectónica se centra en descomponer el sistema en **rebanadas verticales de dominio** (UI, Lógica y Datos) que reflejan los procesos operativos reales del ferretero: catalogar productos, vender en mostrador, reponer inventario y gestionar la relación con clientes y proveedores.

La descomposición funcional se realiza en **módulos autónomos** que comparten una base común de datos y reglas de negocio, pero que mantienen una **separación lógica estricta** por responsabilidad de dominio. Esto permite que cada módulo evolucione de forma independiente sin necesidad de infraestructura distribuida, preservando la simplicidad operativa que exige el público objetivo (dueños y personal con alfabetización digital básica).

El **orden de construcción** sigue un grafo acíclico dirigido (DAG): se inicia con el **Catálogo de Productos** como módulo fundacional (sin dependencias), ya que es la fuente de verdad de la operación. Sobre este se construye el **Punto de Venta** (requiere productos para vender), luego el **Control de Inventario** (requiere ventas para calcular existencias), posteriormente **Compras y Proveedores** (requiere inventario para detectar puntos de reorden) y finalmente **Clientes y Crédito** y **Reportes y Analítica** que consolidan la información de los módulos previos. Cada módulo aporta una capacidad de negocio completa y verificable de forma aislada, permitiendo entregar valor incremental al ferretero desde las primeras iteraciones.

---

## 2. Módulos (Specs)

### 1. Catálogo de Productos con Unidades Flexibles

- **Tipo de Módulo:** `core_foundation`
- **Propósito:** Establecer la fuente de verdad del negocio: el catálogo de productos con sus códigos de barras, categorías, presentaciones múltiples (pieza, metro, kilo, galón, caja, paquete) y precios de venta configurables por unidad de medida. Este módulo habilita la operación de todos los demás procesos (venta, inventario, compras) al proveer la información base del producto.
- **Interacciones de Usuario (Alto Nivel):**
  - El dueño o administrador registra un nuevo producto capturando código de barras, nombre, categoría, unidad de medida base y presentaciones alternativas para mantener un catálogo actualizado.
  - El personal de mostrador consulta el catálogo por código de barras, nombre o categoría para verificar disponibilidad y precio en segundos antes de atender al cliente.
  - El administrador configura precios de venta diferenciados por unidad de medida (ej. precio por pieza vs. precio por caja) y programa actualizaciones masivas desde plantilla Excel.
  - El dueño clasifica productos en categorías y subcategorías (ej. cementos, tuberías, tornillería, herramientas) para facilitar la búsqueda y el análisis posterior de rentabilidad por línea.
  - El administrador desactiva productos descontinuados sin eliminar su historial transaccional para preservar la trazabilidad del negocio.
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. Punto de Venta (POS)

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Habilitar el registro de ventas ágil en mostrador con búsqueda instantánea de productos, cálculo automático de totales, soporte para múltiples formas de pago (efectivo, tarjeta, crédito) y emisión de ticket. Este módulo es el corazón operativo del sistema y la principal fuente de datos transaccionales para los demás módulos.
- **Interacciones de Usuario (Alto Nivel):**
  - El vendedor agrega productos a la venta escaneando código de barras o buscando por nombre, visualizando precio y existencias disponibles en tiempo real.
  - El vendedor aplica descuentos o ajustes de precio autorizados y selecciona la forma de pago (efectivo, tarjeta, crédito a cliente) para completar la transacción.
  - El cajero abre y cierra la caja diaria registrando montos iniciales y finales, y el sistema genera un corte de caja con el detalle de ventas, devoluciones y formas de pago.
  - El vendedor procesa una devolución o cambio de producto consultando el ticket original y validando las condiciones de la devolución.
  - El administrador consulta las ventas realizadas en un turno o día específico para conciliar ingresos y detectar discrepancias.
- **Dependencias:**
  - **Catálogo de Productos con Unidades Flexibles**: Se requiere el catálogo para consultar precios, existencias y descripciones de los productos al momento de registrar la venta.

### 3. Control de Inventario Multialmacén

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Gestionar las existencias físicas de productos en una o múltiples sucursales/bodegas, registrando entradas, salidas, ajustes por merma y transferencias entre almacenes. El módulo mantiene alertas automáticas de stock mínimo y proporciona visibilidad en tiempo real del inventario disponible para la operación de venta y compra.
- **Interacciones de Usuario (Alto Nivel):**
  - El administrador configura almacenes/sucursales y define puntos de reorden y stock de seguridad por producto para activar alertas automáticas de reposición.
  - El encargado registra entradas de inventario por recepción de compra o ajuste manual, capturando cantidades y costos unitarios actualizados.
  - El administrador realiza ajustes de inventario por merma, robo o error de captura, registrando el motivo y generando evidencia para el control interno.
  - El encargado ejecuta transferencias de existencias entre sucursales o bodegas para balancear el stock y evitar quiebres en puntos de venta de alta demanda.
  - El administrador consulta el reporte de existencias por almacén, producto o categoría para conocer el valor del inventario y detectar productos de baja rotación.
- **Dependencias:**
  - **Catálogo de Productos con Unidades Flexibles**: Se requiere el catálogo para identificar los productos cuyo inventario se gestiona y conocer sus unidades de medida.
  - **Punto de Venta (POS)**: Las ventas registradas en el POS decrementan automáticamente el inventario, por lo que se necesita este módulo para mantener existencias actualizadas.

### 4. Gestión de Compras y Proveedores

- **Tipo de Módulo:** `integration_slice`
- **Propósito:** Administrar el ciclo de reposición de inventario: registro de proveedores, creación de órdenes de compra basadas en puntos de reorden, recepción de mercancía y evaluación del desempeño del proveedor (tiempos de entrega y costos históricos). Este módulo conecta la detección de faltantes con la acción de compra para evitar quiebres de stock.
- **Interacciones de Usuario (Alto Nivel):**
  - El administrador registra proveedores con datos de contacto, condiciones de pago y líneas de productos que suministra para agilizar la creación de órdenes.
  - El sistema genera automáticamente una orden de compra sugerida cuando un producto alcanza su punto de reorden, y el dueño la revisa, ajusta cantidades y la envía al proveedor.
  - El encargado recibe la mercancía contra la orden de compra, valida cantidades y costos, y el sistema actualiza automáticamente el inventario con las entradas.
  - El administrador consulta el historial de costos por producto y proveedor para negociar mejores precios y evaluar la rentabilidad de cada compra.
  - El dueño evalúa el tiempo de entrega y la calidad de servicio de cada proveedor para decidir con quién realizar pedidos futuros.
- **Dependencias:**
  - **Catálogo de Productos con Unidades Flexibles**: Se requiere el catálogo para especificar qué productos se compran y a qué proveedor corresponden.
  - **Control de Inventario Multialmacén**: Las alertas de stock mínimo y los puntos de reorden se gestionan en el módulo de inventario, y las recepciones de compra actualizan las existencias.

### 5. Gestión de Clientes y Crédito

- **Tipo de Módulo:** `feature_slice`
- **Propósito:** Administrar la cartera de clientes del negocio, incluyendo datos de contacto, historial de compras y control de ventas a crédito con límites de monto y antigüedad de deuda. Este módulo permite al ferretero tomar decisiones informadas sobre la aprobación de créditos y el seguimiento de cobranza.
- **Interacciones de Usuario (Alto Nivel):**
  - El administrador registra clientes frecuentes con datos básicos de contacto y asigna un límite de crédito según el historial y la política del negocio.
  - El vendedor consulta el saldo pendiente y el historial de pagos de un cliente antes de aprobar una nueva venta a crédito en el POS.
  - El administrador registra abonos o pagos parciales de clientes y el sistema actualiza automáticamente el saldo y la antigüedad de la deuda.
  - El dueño consulta el reporte de cartera vencida para identificar clientes con deudas antiguas y tomar acciones de cobranza.
  - El administrador bloquea temporalmente las ventas a crédito de un cliente que excede su límite o presenta morosidad, manteniendo la opción de venta de contado.
- **Dependencias:**
  - **Catálogo de Productos con Unidades Flexibles**: Se requiere el catálogo para conocer los productos que el cliente puede adquirir y sus precios.
  - **Punto de Venta (POS)**: Las ventas a crédito se originan en el POS, por lo que se necesita este módulo para registrar la transacción y asociarla al cliente.

### 6. Reportes y Analítica

- **Tipo de Módulo:** `reporting_analytics`
- **Propósito:** Consolidar la información operativa generada por los módulos transaccionales (ventas, inventario, compras, clientes) en indicadores de negocio accionables. Este módulo permite al dueño evaluar la rentabilidad del negocio, identificar productos de alta y baja rotación, y tomar decisiones estratégicas basadas en datos.
- **Interacciones de Usuario (Alto Nivel):**
  - El dueño visualiza el dashboard principal con indicadores de ventas diarias, ticket promedio, productos más vendidos y margen de contribución por línea de producto.
  - El administrador genera un reporte de rentabilidad por categoría o producto para decidir qué líneas impulsar, renegociar o descontinuar.
  - El dueño consulta el reporte de rotación de inventario para identificar productos de baja rotación que generan capital ocioso y proponer promociones o liquidaciones.
  - El administrador exporta reportes de ventas por período, vendedor o forma de pago para análisis detallado en herramientas externas.
  - El dueño revisa el reporte de mermas y ajustes de inventario para detectar patrones de pérdida y tomar acciones correctivas.
- **Dependencias:**
  - **Catálogo de Productos con Unidades Flexibles**: Se requiere el catálogo para segmentar los reportes por categoría, producto y unidad de medida.
  - **Punto de Venta (POS)**: Las ventas registradas son la principal fuente de datos para los indicadores de ingresos y rentabilidad.
  - **Control de Inventario Multialmacén**: Los datos de existencias, mermas y rotación provienen de este módulo.
  - **Gestión de Compras y Proveedores**: Los costos de compra y el historial de proveedores alimentan los cálculos de margen y rentabilidad.
  - **Gestión de Clientes y Crédito**: La información de cartera y cobranza se consolida en reportes de antigüedad de deuda y comportamiento de pago.

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| Catálogo de Productos con Unidades Flexibles | Ninguno | Fundacional | Punto de entrada: define la fuente de verdad de productos, precios y unidades de medida que todos los demás módulos consumen. |
| Punto de Venta (POS) | Catálogo de Productos con Unidades Flexibles | Fuerte | Requiere el catálogo para consultar precios y existencias al registrar ventas. Sin productos no hay transacciones de venta. |
| Control de Inventario Multialmacén | Catálogo de Productos con Unidades Flexibles, Punto de Venta (POS) | Fuerte | Requiere el catálogo para identificar productos y el POS para decrementar existencias automáticamente con cada venta. |
| Gestión de Compras y Proveedores | Catálogo de Productos con Unidades Flexibles, Control de Inventario Multialmacén | Fuerte | Requiere el catálogo para especificar productos a comprar y el inventario para detectar puntos de reorden y recibir mercancía. |
| Gestión de Clientes y Crédito | Catálogo de Productos con Unidades Flexibles, Punto de Venta (POS) | Fuerte | Requiere el catálogo para conocer productos adquiribles y el POS para registrar ventas a crédito asociadas al cliente. |
| Reportes y Analítica | Catálogo de Productos, Punto de Venta (POS), Control de Inventario, Compras y Proveedores, Clientes y Crédito | Débil (solo lectura) | Requiere la consolidación de datos transaccionales de todos los módulos previos para generar indicadores y reportes accionables. Se construye al final por ser consumidor de información. |