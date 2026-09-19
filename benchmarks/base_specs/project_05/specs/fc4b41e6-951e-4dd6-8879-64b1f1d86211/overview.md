# Overview: Catálogo de Productos e Inventario

## 1. Problema y Objetivo

**Problema:** Las ferreterías tradicionales gestionan su catálogo de productos y control de inventario mediante cuadernos, hojas de cálculo y la memoria del personal. Esta práctica genera errores de inventario, desabastecimiento de productos de alta rotación y sobrecompra de artículos de baja demanda. Además, la naturaleza del rubro ferretero exige manejar productos que se venden y controlan en múltiples unidades de medida (unidad, metro, kilo, caja, galón), una complejidad que las soluciones genéricas del mercado no cubren adecuadamente. Sin un registro único y confiable de productos, precios y stock, todos los procesos posteriores del negocio (ventas, compras, reportes) operan sobre información inconsistente.

**Objetivo:** Establecer el registro único y centralizado de productos del negocio ferretero, con su categorización, precios de compra y venta, niveles de stock y soporte para múltiples unidades de medida con conversión automática entre ellas. Este módulo constituye la columna vertebral del sistema: define las entidades base (productos, categorías, stock) que todos los demás módulos consumen, garantizando que la información de inventario sea precisa, consultable en tiempo real y sirva como fuente única de verdad para el resto de la plataforma.

## 2. Usuarios Involucrados

- **Propietario de ferretería**: Registra nuevos productos definiendo su categoría, unidad base de medida, precios de compra y venta, y stock inicial. Configura los niveles de stock mínimo que activarán alertas de reposición e importa el catálogo inicial desde plantillas de hoja de cálculo para migrar datos históricos.
- **Encargado de mostrador / vendedor**: Consulta el stock disponible de un producto en tiempo real durante la atención al cliente, visualizando la equivalencia entre unidades de medida (ej. un clavo puede venderse por unidad o por kilo) para confirmar disponibilidad y evitar perder ventas.
- **Responsable de compras / reposición**: Realiza ajustes manuales de inventario para corregir diferencias detectadas en conteos físicos o mermas, y consulta los niveles de stock y umbrales configurados para planificar la reposición de productos.

## 3. Alcance (Scope)

### Dentro del Alcance (In)
- Registro y administración de productos con su información descriptiva, categoría asignada y estado de activación.
- Gestión de categorías de productos para organizar y clasificar el catálogo.
- Definición de múltiples unidades de medida por producto (unidad, metro, kilo, caja, galón) con su unidad base y factores de conversión automática entre ellas.
- Registro de precios de compra y venta por producto, con capacidad de actualización manual o mediante carga masiva desde plantilla.
- Control de niveles de stock por producto, incluyendo stock inicial, stock disponible en tiempo real y stock mínimo configurable.
- Ajustes manuales de inventario para corregir diferencias por conteos físicos o mermas.
- Importación del catálogo inicial de productos desde plantilla de hoja de cálculo, migrando datos históricos de al menos 12 meses sin pérdida de información.
- Consulta de stock disponible en tiempo real con visualización de equivalencias entre unidades de medida.

### Fuera del Alcance (Out)
- Registro de transacciones de venta o descuento automático de inventario por ventas (corresponde al módulo de Punto de Venta).
- Actualización automática de stock por recepción de mercadería u órdenes de compra (corresponde al módulo de Compras y Reposición).
- Generación de alertas automáticas de stock mínimo y reportes de rotación de inventario (corresponde al módulo de Reportes, Tablero y Alertas).
- Integración con básculas electrónicas o lectores de código de barras avanzados.
- Gestión de múltiples sucursales o sedes.
- Facturación electrónica o integración con servicios tributarios gubernamentales.
- Módulo de contabilidad completa.

## 4. Dependencias y Restricciones

- **Upstream**: Ninguna. Este es un módulo fundacional. Define las entidades base (productos, categorías, stock) que todos los demás módulos consumen, por lo que no depende de ningún otro módulo del sistema.
