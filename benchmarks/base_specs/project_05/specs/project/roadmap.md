# Roadmap: Ferretería

## 1. Visión y Estrategia de Arquitectura

El sistema se concibe como un **Monolito Modular** centrado en el dominio ferretero, donde cada módulo representa una capacidad de negocio autónoma y desacoplada. La estrategia de descomposición sigue el principio de **rebanadas verticales**: cada módulo integra su propia interfaz de usuario, lógica de negocio y persistencia de datos, permitiendo que el equipo de desarrollo entregue valor funcional completo de forma incremental.

La arquitectura se organiza alrededor de **cinco módulos funcionales** que reflejan el flujo operativo natural de una ferretería: primero se establece el **catálogo de productos** como base del negocio; sobre este se construye el **punto de venta** que genera las transacciones comerciales; el módulo de **clientes y crédito** se apoya en la actividad de ventas para gestionar la cartera; el módulo de **compras y proveedores** se conecta con el inventario para garantizar la reposición; y finalmente el módulo de **reportes y alertas** consolida la información de todos los módulos anteriores para la toma de decisiones.

Cada módulo es autónomo en su lógica interna pero expone interfaces claras hacia los demás, manteniendo un acoplamiento controlado y una evolución independiente. Esta estrategia permite que el sistema opere en equipos de gama media con recursos limitados, ofreciendo una experiencia de usuario simple y enfocada en la operación diaria del negocio ferretero.

---

## 2. Módulos (Specs)

### 1. Catálogo de Productos e Inventario

- **Tipo de Módulo:** core_foundation
- **Propósito:** Gestionar el registro único de productos con sus categorías, precios, stock y múltiples unidades de medida (unidad, metro, kilo, caja, galón). Este módulo es la columna vertebral del sistema, ya que todos los demás procesos (ventas, compras, reportes) consumen la información de inventario aquí administrada.
- **Interacciones de Usuario (Alto Nivel):**
  - El propietario registra un nuevo producto definiendo su categoría, unidad base de medida, precios de compra y venta, y stock inicial.
  - El encargado de mostrador consulta el stock disponible de un producto en tiempo real, visualizando la equivalencia entre unidades de medida (ej. un clavo puede venderse por unidad o por kilo).
  - El propietario configura los niveles de stock mínimo para cada producto, estableciendo los umbrales que activarán las alertas de reposición.
  - El responsable de compras realiza ajustes manuales de inventario para corregir diferencias detectadas en conteos físicos o mermas.
  - El propietario importa el catálogo inicial de productos desde una plantilla de hoja de cálculo, migrando datos históricos de al menos 12 meses sin pérdida de información.
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. Punto de Venta (POS) y Gestión de Caja

- **Tipo de Módulo:** feature_slice
- **Propósito:** Registrar las ventas diarias de forma ágil y eficiente, permitiendo al vendedor atender al cliente en mostrador con búsqueda rápida de productos, cálculo automático de impuestos y descuentos, y generación de comprobantes (boleta/factura). Incluye el control de la caja diaria con apertura, cierre y arqueo.
- **Interacciones de Usuario (Alto Nivel):**
  - El vendedor realiza una venta buscando productos por nombre o categoría, verificando stock disponible en tiempo real y confirmando la transacción con cálculo automático de impuestos y descuentos.
  - El vendedor genera el comprobante de venta (boleta o factura) al finalizar la transacción, seleccionando el tipo según el requerimiento del cliente.
  - El encargado abre la caja al inicio del turno con un monto inicial y la cierra al final del día, registrando las ventas realizadas y las diferencias de arqueo.
  - El vendedor consulta el historial de ventas del día para informar al cliente sobre transacciones recientes o realizar anulaciones autorizadas.
  - El vendedor registra una venta a crédito para un cliente registrado, verificando su límite disponible antes de confirmar la operación.
- **Dependencias:**
  - **Catálogo de Productos e Inventario**: El POS requiere consultar el stock disponible y los precios actualizados de cada producto al momento de registrar una venta, así como descontar automáticamente las unidades vendidas del inventario.

### 3. Gestión de Clientes y Crédito

- **Tipo de Módulo:** feature_slice
- **Propósito:** Administrar la base de datos de clientes del negocio ferretero, registrando su información personal, historial de compras y estado de cuenta. Controla las cuentas por cobrar y los límites de crédito otorgados a clientes frecuentes como constructores o empresas.
- **Interacciones de Usuario (Alto Nivel):**
  - El vendedor registra un nuevo cliente capturando sus datos de contacto y asignando un límite de crédito inicial si el propietario lo autoriza.
  - El vendedor consulta el historial de compras y el estado de cuenta de un cliente antes de ofrecerle una venta a crédito.
  - El propietario registra los abonos realizados por un cliente a su cuenta por cobrar, actualizando automáticamente su saldo pendiente.
  - El vendedor genera una cotización de materiales para un cliente constructor, verificando su límite de crédito disponible antes de confirmar la venta.
  - El propietario revisa el listado de clientes con saldos vencidos para gestionar la cobranza y decidir sobre la suspensión temporal de crédito.
- **Dependencias:**
  - **Punto de Venta (POS) y Gestión de Caja**: El módulo de clientes requiere del historial de ventas registradas en el POS para construir el historial de compras del cliente y calcular su saldo pendiente por ventas a crédito.

### 4. Compras y Reposición de Inventario

- **Tipo de Módulo:** feature_slice
- **Propósito:** Gestionar el proceso de aprovisionamiento de productos, desde la creación de órdenes de compra a proveedores hasta la recepción de mercadería con actualización automática del stock. Mantiene el historial de precios por proveedor para optimizar las decisiones de compra.
- **Interacciones de Usuario (Alto Nivel):**
  - El responsable de compras crea una orden de compra seleccionando productos que han alcanzado su stock mínimo, con cantidades sugeridas según el historial de rotación.
  - El responsable de compras registra la recepción de mercadería contra una orden de compra existente, actualizando automáticamente el stock de cada producto recibido.
  - El propietario consulta el historial de precios de compra por proveedor para negociar mejores condiciones y evaluar el desempeño de cada proveedor.
  - El responsable de compras registra un nuevo proveedor con sus datos de contacto, condiciones de pago y productos que suministra habitualmente.
  - El propietario revisa el listado de órdenes de compra pendientes de recepción para dar seguimiento a los pedidos realizados.
- **Dependencias:**
  - **Catálogo de Productos e Inventario**: El módulo de compras actualiza los niveles de stock del catálogo al recibir mercadería y consulta los niveles mínimos configurados para sugerir cantidades de reposición.
  - **Gestión de Clientes y Crédito**: El módulo de compras se apoya en la información de rotación de productos derivada de las ventas registradas para priorizar qué productos reponer.

### 5. Reportes, Tablero y Alertas de Negocio

- **Tipo de Módulo:** reporting_analytics
- **Propósito:** Consolidar la información operativa del negocio en un tablero ejecutivo con indicadores clave de desempeño, permitiendo al propietario tomar decisiones basadas en datos. Genera alertas automáticas de stock mínimo y reportes de ventas, rentabilidad y rotación de inventario.
- **Interacciones de Usuario (Alto Nivel):**
  - El propietario visualiza el tablero principal con indicadores de ventas diarias, productos más vendidos, margen por línea de producto y cuentas por cobrar pendientes.
  - El propietario genera un reporte de rentabilidad por categoría de producto para identificar las líneas más lucrativas del negocio.
  - El responsable de compras recibe alertas automáticas cuando un producto alcanza su stock mínimo, con acceso directo a la creación de la orden de compra correspondiente.
  - El propietario consulta el reporte de rotación de inventario para identificar productos de baja demanda y evitar sobrecompra.
  - El propietario exporta los reportes de ventas e inventario para respaldar la toma de decisiones o compartirlos con su contador externo.
- **Dependencias:**
  - **Catálogo de Productos e Inventario**: Los reportes de inventario y alertas de stock mínimo requieren los niveles de stock y umbrales configurados en el catálogo de productos.
  - **Punto de Venta (POS) y Gestión de Caja**: Los reportes de ventas diarias, productos más vendidos y márgenes se construyen a partir de las transacciones registradas en el POS.
  - **Gestión de Clientes y Crédito**: El tablero de cuentas por cobrar y el reporte de clientes morosos se alimentan de la información de crédito administrada en este módulo.
  - **Compras y Reposición de Inventario**: Las alertas de reposición se vinculan con las órdenes de compra para dar seguimiento al ciclo de aprovisionamiento.

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| Catálogo de Productos e Inventario | Ninguno | Fundacional | Punto de entrada: define las entidades base (productos, categorías, stock) que todos los demás módulos consumen |
| Punto de Venta (POS) y Gestión de Caja | Catálogo de Productos e Inventario | Fuerte | Requiere consultar stock y precios del catálogo para registrar ventas y descontar inventario en tiempo real |
| Gestión de Clientes y Crédito | Punto de Venta (POS) y Gestión de Caja | Fuerte | Requiere el historial de ventas del POS para construir el historial de compras del cliente y calcular saldos por ventas a crédito |
| Compras y Reposición de Inventario | Catálogo de Productos e Inventario, Gestión de Clientes y Crédito | Medio | Requiere niveles de stock del catálogo para sugerir reposición y datos de rotación derivados de las ventas para priorizar productos |
| Reportes, Tablero y Alertas de Negocio | Catálogo de Productos e Inventario, Punto de Venta (POS), Gestión de Clientes y Crédito, Compras y Reposición | Fuerte | Requiere datos consolidados de todos los módulos anteriores para generar indicadores, reportes y alertas de negocio |