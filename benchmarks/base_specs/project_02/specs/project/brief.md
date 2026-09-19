# Supermercado

## Resumen Ejecutivo
Supermercado es una plataforma integral de gestión empresarial diseñada para operadores de supermercados de tamaño pequeño y mediano que necesitan centralizar sus operaciones diarias. El producto digitaliza y unifica los procesos de inventario, punto de venta (POS), compras a proveedores y administración de personal en una única solución. Su objetivo es eliminar la dependencia de herramientas dispersas (hojas de cálculo, cajas registradoras independientes) para reducir pérdidas por merma y errores operativos.

## Problema
Los supermercados independientes y de cadena pequeña suelen operar con sistemas fragmentados: el control de inventario se lleva en hojas de cálculo, la facturación en cajas registradoras básicas sin conexión a stock, y la gestión de proveedores se realiza por teléfono o papel. Esta falta de integración provoca desabastecimiento de productos de alta rotación, sobrecompra de artículos de baja demanda, y desconocimiento en tiempo real de la rentabilidad del negocio. Las soluciones ERP existentes en el mercado son costosas, complejas de implementar y están diseñadas para grandes cadenas, lo que las hace inaccesibles para el segmento objetivo.

## Público Objetivo
- **Gerente/Dueño de Supermercado**: Necesita visibilidad en tiempo real de ventas, rentabilidad y niveles de stock para tomar decisiones de compra y pricing sin depender de reportes manuales elaborados por su equipo.
- **Encargado de Bodega/Inventario**: Requiere un sistema que le permita registrar entradas y salidas de mercancía, realizar conteos cíclicos y alertar sobre productos bajo mínimos para evitar quiebres de stock.
- **Cajero**: Necesita un interfaz de punto de venta (POS) rápido e intuitivo que valide precios y descuentos automáticamente, reduciendo errores de digitación y agilizando las filas.
- **Administrador/Contador**: Requiere reportes financieros consolidados (ventas por categoría, márgenes, cuentas por pagar a proveedores) para la declaración de impuestos y la planificación de flujo de caja.

## Propuesta de Valor
Supermercado se distingue por ofrecer una suite de gestión completa con un costo de implementación accesible y una curva de aprendizaje mínima. A diferencia de los ERP corporativos, el producto está pre-configurado con lógica de negocio específica para retail de alimentos (manejo de unidades de medida por kilo/unidad, control de fechas de vencimiento, y cálculo de merma). Su arquitectura modular permite a los pequeños operadores empezar solo con el POS e inventario, y escalar a módulos de compras y RRHH a medida que crecen, sin necesidad de consultores técnicos.

## Capacidades Clave
1. **Control de Inventario en Tiempo Real**: Registro de entradas y salidas de mercancía con soporte para múltiples unidades de medida (unidad, kilo, litro) y lotes con fecha de vencimiento para priorizar la venta de productos próximos a expirar.
2. **Punto de Venta (POS) Integrado**: Interfaz de cobro táctil que descuenta automáticamente el stock al realizar la venta, admite múltiples métodos de pago (efectivo, tarjeta, transferencia) y gestiona devoluciones.
3. **Gestión de Compras y Proveedores**: Generación de órdenes de compra automáticas basadas en puntos de reorden, registro de historial de precios por proveedor y control de cuentas por pagar.
4. **Panel de Indicadores (Dashboard)**: Visualización de métricas clave como ventas por hora, ticket promedio, productos más vendidos y margen de contribución por categoría, accesible desde cualquier dispositivo con navegador.
5. **Gestión de Usuarios y Roles**: Perfiles de acceso diferenciados (administrador, cajero, bodeguero) con permisos granulares para evitar modificaciones no autorizadas de precios o eliminación de registros.

## Casos de Uso Principales
- Cuando un producto de la categoría "Lácteos" alcanza su stock mínimo configurado, el Gerente puede generar automáticamente una orden de compra sugerida al proveedor habitual para evitar el quiebre de stock durante el fin de semana.
- Cuando un cliente devuelve un producto perecedero en mal estado, el Cajero puede procesar la devolución en el POS, lo que genera automáticamente un ajuste de inventario y registra la pérdida como merma para su análisis posterior.
- Cuando el Encargado de Bodega recibe un pedido del proveedor, puede verificar el conteo físico contra la orden de compra en una tablet, registrando las diferencias de cantidad o precio antes de confirmar la recepción.

## Alcance

### Dentro del Alcance
- Gestión de catálogo de productos con códigos de barras, precios de venta y costo.
- Operación de caja registradora (venta, anulación, devolución, descuentos).
- Control de inventario con alertas de stock mínimo y ajustes por merma.
- Emisión de reportes básicos de ventas, inventario y rentabilidad.
- Gestión de usuarios con roles y permisos.

### Fuera del Alcance
- Módulo de contabilidad general completa (libro diario, balance general) — se integrará con software contable externo.
- Gestión de clientes frecuentes o programa de lealtad.
- Ventas por canal e-commerce o marketplace.
- Módulo de recursos humanos avanzado (nómina, asistencia) — solo se gestionarán roles y permisos operativos.
- Facturación electrónica con validación fiscal en tiempo real (se implementará en una fase posterior).

### Supuestos y Dependencias
- El supermercado cuenta con conexión a internet estable para el funcionamiento del sistema en la nube.
- Los productos poseen códigos de barras estándar (EAN/UPC) o el supermercado está dispuesto a imprimir etiquetas internas.
- Se requiere un lector de códigos de barras e impresora de tickets compatible con el sistema.
- La adopción del sistema depende de la disposición del personal a migrar desde procesos manuales.

## Métricas de Éxito
- **Reducción de merma**: Disminuir las pérdidas por productos vencidos o dañados en un 15% dentro de los primeros 6 meses de operación.
- **Precisión de inventario**: Alcanzar un 95% de exactitud entre el stock registrado y el conteo físico en auditorías trimestrales.
- **Tiempo de checkout**: Reducir el tiempo promedio de atención en caja en un 20% (de 4 minutos a 3.2 minutos por transacción) al cuarto mes.
- **Adopción del sistema**: Lograr que el 100% de las transacciones de venta se registren a través del POS (eliminando cajas manuales) en el primer mes.

## Restricciones
- **Presupuesto**: El costo total de implementación (licencias, hardware básico y capacitación) no debe exceder los $5,000 USD por local para asegurar la viabilidad comercial en el segmento objetivo.
- **Técnica**: El sistema debe ser accesible desde dispositivos de gama media (tablets y PCs con especificaciones básicas) y operar correctamente con conexiones de internet de baja velocidad (mínimo 2 Mbps).
- **Legal**: El manejo de datos de transacciones debe cumplir con las regulaciones locales de protección de datos del consumidor.
- **Capacitación**: El personal de caja y bodega debe poder operar el sistema con una capacitación máxima de 8 horas, sin requerir conocimientos técnicos previos.