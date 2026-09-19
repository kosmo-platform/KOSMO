# Ferretería

## Resumen Ejecutivo
Ferretería es una aplicación de gestión integral diseñada para administrar todos los procesos operativos y comerciales de un negocio de ferretería. Centraliza el control de inventario, ventas, compras, proveedores y clientes en una única plataforma, eliminando la dependencia de métodos manuales y hojas de cálculo. El producto permite al ferretero tomar decisiones basadas en datos en tiempo real, reduciendo pérdidas por mermas y desabasto.

## Problema
Las ferreterías tradicionales gestionan su operación con cuadernos, hojas de cálculo y memoria del personal, lo que genera errores de inventario, falta de trazabilidad en precios y dificultad para identificar productos de baja rotación. Las soluciones ERP genéricas existentes son costosas, complejas de implementar y no se adaptan a la lógica particular del negocio ferretero (miles de SKUs, venta por unidad/metros/kilogramos, y alta rotación de productos de bajo margen). Esta falta de control provoca pérdidas económicas por obsolescencia de stock, quiebres de inventario en artículos de alta demanda y nula visibilidad de la rentabilidad real del negocio.

## Público Objetivo
- **Dueño de ferretería independiente**: Necesita controlar su inventario y ventas sin contratar personal administrativo adicional. Busca una herramienta simple que le permita saber qué productos comprar, cuándo y a qué precio vender para maximizar su margen.
- **Administrador/Encargado de sucursal**: Responsable de la operación diaria (caja, recepción de mercancía y atención a clientes). Requiere un sistema rápido para consultar existencias, registrar ventas y generar reportes de cierre sin depender del dueño.
- **Personal de mostrador**: Necesita consultar precios y disponibilidad de forma inmediata para dar atención ágil al cliente y evitar ventas perdidas por demoras en la búsqueda de información.

## Propuesta de Valor
Plataforma vertical especializada en la lógica del negocio ferretero, con un modelo de precios accesible para PyMEs. A diferencia de los ERP genéricos, incluye unidades de medida flexibles (pieza, metro, kilo, galón), manejo de productos por código de barras y alertas automáticas de reposición. Su implementación toma menos de una semana y no requiere conocimientos técnicos previos, permitiendo al ferretero recuperar el control de su negocio desde el primer día.

## Capacidades Clave
1. **Gestión de Inventario Multialmacén**: Control de existencias por sucursal o bodega con alertas automáticas de stock mínimo y cálculo de mermas.
2. **Punto de Venta (POS)**: Registro de ventas rápido con búsqueda por código de barras, nombre o categoría, soporte para múltiples formas de pago y emisión de ticket.
3. **Gestión de Compras y Proveedores**: Creación de órdenes de compra basadas en puntos de reorden, registro de costos históricos y evaluación de tiempos de entrega por proveedor.
4. **Catálogo de Productos con Unidades Flexibles**: Configuración de precios por unidad de medida (pieza, metro, kilo) y manejo de presentaciones múltiples (caja, paquete, unidad).
5. **Gestión de Clientes y Crédito**: Registro de clientes frecuentes, control de ventas a crédito con límites de monto y antigüedad de deuda.
6. **Reportes y Analítica**: Dashboard con indicadores de ventas diarias, productos más vendidos, rentabilidad por línea y rotación de inventario.

## Casos de Uso Principales
- Cuando un cliente solicita un producto específico en mostrador, el personal puede consultar disponibilidad y precio en segundos para concretar la venta sin errores.
- Cuando el stock de un artículo (ej. cemento) alcanza el punto mínimo, el sistema genera automáticamente una alerta y una orden de compra sugerida para que el dueño realice el pedido al proveedor antes de quedarse sin existencias.
- Cuando el dueño necesita evaluar la rentabilidad del negocio al cierre de mes, puede generar un reporte de ventas por categoría y margen de contribución para decidir qué líneas de producto impulsar o descontinuar.
- Cuando un cliente constructor solicita crédito, el administrador puede consultar su historial de pagos y saldo pendiente para aprobar o rechazar la operación con información objetiva.

## Alcance

### Dentro del Alcance
- Registro y administración de productos con código de barras, categorías y múltiples unidades de medida.
- Módulo de punto de venta con facturación básica (ticket) y control de caja diaria.
- Control de inventario con entradas, salidas, ajustes y transferencias entre almacenes.
- Gestión de compras con órdenes de compra y registro de proveedores.
- Módulo de clientes con historial de compras y gestión de crédito.
- Reportes operativos: ventas, inventario, rentabilidad y rotación.
- Acceso multiusuario con roles (dueño, administrador, vendedor).

### Fuera del Alcance
- Facturación electrónica (CFDI) y cumplimiento fiscal avanzado.
- Integración con plataformas de comercio electrónico o marketplace.
- Módulo de nómina y gestión de recursos humanos.
- Aplicación móvil nativa para clientes finales.
- Gestión de mantenimiento de herramientas o renta de equipo.
- Módulo contable completo (pólizas, balanza, impuestos).

### Supuestos y Dependencias
- El negocio cuenta con acceso a internet estable y al menos un dispositivo (computadora o tableta) en el punto de venta.
- Los precios de los productos se actualizan manualmente o mediante carga masiva desde plantilla Excel.
- El ferretero o su personal tienen disposición para capturar el inventario inicial antes del arranque operativo.
- La adopción de la herramienta depende de la disposición del dueño para migrar de sus métodos actuales (cuaderno/Excel) al sistema digital.

## Métricas de Éxito
- **Reducción de quiebres de stock**: Disminuir en 30% los casos de productos agotados en artículos de alta rotación dentro de los primeros 6 meses.
- **Adopción del sistema**: Lograr que el 80% de las ventas diarias se registren a través de la plataforma al finalizar el primer trimestre.
- **Reducción de mermas**: Disminuir en 20% las pérdidas por productos vencidos u obsoletos durante el primer año de operación.
- **Tiempo de atención al cliente**: Reducir el tiempo promedio de consulta de precio/disponibilidad de 5 minutos a menos de 1 minuto en el primer semestre.

## Restricciones
- El presupuesto de implementación no debe exceder el equivalente a 3 meses de renta del local, limitando la inversión en hardware y licencias.
- El sistema debe ser operable por personal con nivel básico de alfabetización digital, lo que restringe la complejidad de la interfaz.
- El producto debe funcionar en equipos de gama media con sistemas operativos Windows 10 o superior y conexiones de internet de baja velocidad.
- El cumplimiento de la normativa local de protección de datos limita el almacenamiento de información de clientes a datos básicos de contacto y operaciones de compra-venta.