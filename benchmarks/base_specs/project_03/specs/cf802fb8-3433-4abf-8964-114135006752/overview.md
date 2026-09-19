# Overview: Catálogo de Productos con Unidades Flexibles

## 1. Problema y Objetivo

**Problema:** Las ferreterías tradicionales gestionan su catálogo de productos mediante cuadernos, hojas de cálculo y la memoria del personal, lo que genera errores de inventario, falta de trazabilidad en precios y dificultad para identificar productos de baja rotación. Los ERP genéricos existentes no se adaptan a la lógica particular del negocio ferretero, que maneja miles de SKUs, vende por unidades flexibles (pieza, metro, kilo, galón) y presenta múltiples presentaciones por producto (caja, paquete, unidad). Esta falta de una fuente de verdad centralizada provoca pérdidas económicas por obsolescencia de stock, quiebres de inventario en artículos de alta demanda y nula visibilidad de la rentabilidad real del negocio.

**Objetivo:** Establecer la fuente de verdad del negocio mediante un catálogo de productos centralizado que registre códigos de barras, categorías, presentaciones múltiples y precios de venta configurables por unidad de medida. Este módulo habilita la operación de todos los demás procesos del sistema (venta, inventario, compras) al proveer la información base del producto, permitiendo al ferretero mantener un catálogo actualizado, consultable en segundos y trazable a lo largo de toda la operación.

## 2. Usuarios Involucrados

- **Dueño de ferretería**: Clasifica productos en categorías y subcategorías (ej. cementos, tuberías, tornillería, herramientas) para facilitar la búsqueda y el análisis posterior de rentabilidad por línea. Necesita un catálogo confiable que le permita tomar decisiones de compra y precio basadas en datos.
- **Administrador/Encargado de sucursal**: Registra nuevos productos capturando código de barras, nombre, categoría, unidad de medida base y presentaciones alternativas. Configura precios de venta diferenciados por unidad de medida y programa actualizaciones masivas desde plantilla Excel. Desactiva productos descontinuados sin eliminar su historial transaccional.
- **Personal de mostrador**: Consulta el catálogo por código de barras, nombre o categoría para verificar disponibilidad y precio en segundos antes de atender al cliente, evitando ventas perdidas por demoras en la búsqueda de información.

## 3. Alcance (Scope)

### Dentro del Alcance (In)
- Registro y administración de productos con código de barras, nombre, descripción y estado activo/inactivo.
- Gestión de categorías y subcategorías jerárquicas (ej. cementos, tuberías, tornillería, herramientas) para clasificar productos.
- Definición de una unidad de medida base por producto (pieza, metro, kilo, galón).
- Configuración de presentaciones múltiples por producto (pieza, metro, kilo, galón, caja, paquete) con sus respectivos factores de conversión.
- Configuración de precios de venta diferenciados por unidad de medida/presentación.
- Búsqueda de productos por código de barras, nombre o categoría.
- Carga masiva de productos y actualización de precios desde plantilla Excel.
- Desactivación lógica de productos descontinuados preservando su historial transaccional.
- Consulta de disponibilidad y precio de un producto en tiempo real.

### Fuera del Alcance (Out)
- Gestión de existencias físicas, stock mínimo y alertas de reposición (corresponde al módulo de Control de Inventario Multialmacén).
- Registro de ventas, cálculo de totales y emisión de tickets (corresponde al módulo de Punto de Venta).
- Gestión de proveedores, órdenes de compra y costos históricos de compra (corresponde al módulo de Gestión de Compras y Proveedores).
- Registro de clientes, crédito y cobranza (corresponde al módulo de Gestión de Clientes y Crédito).
- Generación de reportes de rentabilidad, rotación y analítica (corresponde al módulo de Reportes y Analítica).
- Facturación electrónica (CFDI) y cumplimiento fiscal avanzado.
- Integración con plataformas de comercio electrónico o marketplace.
- Aplicación móvil nativa para clientes finales.

## 4. Dependencias y Restricciones

- **Upstream**: Ninguna. Este es un módulo fundacional.

- **Restricciones**:
  - El sistema debe ser operable por personal con nivel básico de alfabetización digital, lo que restringe la complejidad de la interfaz de registro y consulta.
  - El producto debe funcionar en equipos de gama media con sistemas operativos Windows 10 o superior y conexiones de internet de baja velocidad.
  - Los precios de los productos se actualizan manualmente o mediante carga masiva desde plantilla Excel.
  - El ferretero o su personal tienen disposición para capturar el inventario inicial antes del arranque operativo.
