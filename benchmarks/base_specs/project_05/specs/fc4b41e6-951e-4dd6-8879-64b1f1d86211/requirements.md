# Requisitos: Catálogo de Productos e Inventario

## Requisitos

### Requisito 1: Registro y administración de productos
**Objetivo:** Como Propietario de ferretería, quiero registrar y administrar productos con su información descriptiva, categoría y estado de activación, para mantener un catálogo único y confiable que sirva como fuente de verdad para el resto del sistema.

#### Criterios de Aceptación
1. When el propietario registra un nuevo producto, the system shall almacenar su información descriptiva, categoría asignada, unidad base de medida, precios de compra y venta, y stock inicial.
2. If el propietario intenta registrar un producto con información descriptiva incompleta o sin categoría asignada, the system shall rechazar el registro e indicar los campos obligatorios faltantes.
3. While un producto se encuentra registrado en el catálogo, the system shall permitir su actualización de información descriptiva, categoría y precios.
4. Where el propietario desactiva un producto, the system shall cambiar su estado de activación a inactivo sin eliminar su registro histórico.
5. The system shall mantener un registro único de cada producto, de modo que no existan duplicados en el catálogo.

### Requisito 2: Gestión de categorías de productos
**Objetivo:** Como Propietario de ferretería, quiero crear y administrar categorías de productos, para organizar y clasificar el catálogo de manera estructurada.

#### Criterios de Aceptación
1. When el propietario crea una nueva categoría, the system shall almacenarla y permitir su asignación a uno o más productos.
2. If el propietario intenta eliminar una categoría que tiene productos asignados, the system shall impedir la eliminación hasta que los productos sean reasignados a otra categoría.
3. While un producto está asociado a una categoría, the system shall permitir cambiar su categoría a otra existente.
4. The system shall permitir consultar los productos pertenecientes a una categoría específica.

### Requisito 3: Múltiples unidades de medida con conversión automática
**Objetivo:** Como Propietario de ferretería, quiero definir múltiples unidades de medida por producto (unidad, metro, kilo, caja, galón) con su unidad base y factores de conversión, para gestionar productos que se venden y controlan en distintas unidades.

#### Criterios de Aceptación
1. When el propietario configura un producto, the system shall permitir definir una unidad base de medida y una o más unidades de medida alternativas entre las opciones: unidad, metro, kilo, caja y galón.
2. When el propietario define una unidad de medida alternativa para un producto, the system shall requerir el factor de conversión que la relaciona con la unidad base.
3. While se consulta el stock de un producto, the system shall mostrar la equivalencia del stock disponible expresado en cada una de las unidades de medida configuradas, aplicando la conversión automática según el factor definido.
4. If el propietario intenta configurar una unidad de medida sin especificar su factor de conversión respecto a la unidad base, the system shall rechazar la configuración.
5. The system shall permitir que un mismo producto tenga asociadas hasta cinco unidades de medida distintas (unidad, metro, kilo, caja, galón) con su unidad base claramente identificada.

### Requisito 4: Registro y actualización de precios de compra y venta
**Objetivo:** Como Propietario de ferretería, quiero registrar y actualizar los precios de compra y venta de cada producto, para mantener información de precios precisa y actualizada.

#### Criterios de Aceptación
1. When el propietario registra o actualiza un producto, the system shall almacenar su precio de compra y su precio de venta.
2. If el propietario intenta registrar un precio de venta menor o igual a cero, the system shall rechazar el valor e indicar que el precio debe ser mayor a cero.
3. While el propietario actualiza los precios de un producto de forma manual, the system shall guardar los nuevos valores reemplazando los anteriores.
4. Where el propietario realiza una carga masiva de precios desde una plantilla de hoja de cálculo, the system shall actualizar los precios de compra y venta de los productos correspondientes según los datos de la plantilla.
5. The system shall permitir la actualización manual o masiva de precios sin afectar los niveles de stock del producto.

### Requisito 5: Control de niveles de stock
**Objetivo:** Como Propietario de ferretería, quiero controlar los niveles de stock por producto incluyendo stock inicial, stock disponible en tiempo real y stock mínimo configurable, para conocer la disponibilidad exacta de cada artículo.

#### Criterios de Aceptación
1. When el propietario registra un nuevo producto, the system shall permitir definir su stock inicial en la unidad base de medida.
2. While un producto está activo en el catálogo, the system shall mantener y exponer su stock disponible en tiempo real, expresado en la unidad base de medida.
3. When el propietario configura un producto, the system shall permitir definir un nivel de stock mínimo que servirá como umbral de reposición.
4. If el stock disponible de un producto se encuentra por debajo del stock mínimo configurado, the system shall reflejar dicha condición en la consulta de inventario sin generar alertas automáticas (las alertas corresponden al módulo de Reportes, Tablero y Alertas).
5. The system shall permitir consultar el stock disponible de cualquier producto en tiempo real durante la atención al cliente.

### Requisito 6: Ajustes manuales de inventario
**Objetivo:** Como Responsable de compras/reposición, quiero realizar ajustes manuales de inventario, para corregir diferencias detectadas en conteos físicos o mermas.

#### Criterios de Aceptación
1. When el responsable de compras realiza un ajuste manual de inventario sobre un producto, the system shall modificar el stock disponible del producto según el valor ajustado.
2. When el responsable de compras registra un ajuste manual, the system shall requerir el motivo del ajuste (conteo físico o merma) y el nuevo valor de stock.
3. If el ajuste manual resulta en un stock disponible negativo, the system shall rechazar el ajuste e indicar que el stock no puede ser negativo.
4. While se realiza un ajuste manual de inventario, the system shall actualizar el stock disponible del producto de forma inmediata para que la nueva cantidad sea visible en consultas posteriores.
5. The system shall registrar el ajuste manual asociado al producto, su motivo y el valor resultante, sin afectar los precios ni la configuración de unidades de medida del producto.

### Requisito 7: Importación del catálogo inicial desde plantilla
**Objetivo:** Como Propietario de ferretería, quiero importar el catálogo inicial de productos desde una plantilla de hoja de cálculo, para migrar datos históricos de al menos 12 meses sin pérdida de información.

#### Criterios de Aceptación
1. When el propietario importa el catálogo inicial desde una plantilla de hoja de cálculo, the system shall cargar los productos con su información descriptiva, categoría, precios, unidades de medida y stock inicial.
2. If la plantilla de importación contiene productos con datos incompletos o inconsistentes, the system shall identificar y reportar los errores sin cargar los registros inválidos.
3. While se realiza la importación del catálogo, the system shall preservar los datos históricos de al menos 12 meses sin pérdida de información.
4. Where la plantilla contiene productos que ya existen en el catálogo, the system shall aplicar la regla de actualización definida (actualizar o rechazar) según la configuración de la importación.
5. The system shall permitir la carga masiva de precios de compra y venta mediante la misma plantilla de importación.

### Requisito 8: Consulta de stock disponible en tiempo real con equivalencias
**Objetivo:** Como Encargado de mostrador/vendedor, quiero consultar el stock disponible de un producto en tiempo real visualizando la equivalencia entre unidades de medida, para confirmar disponibilidad durante la atención al cliente y evitar perder ventas.

#### Criterios de Aceptación
1. When el vendedor consulta el stock de un producto durante la atención al cliente, the system shall mostrar el stock disponible en tiempo real expresado en la unidad base de medida.
2. While el producto tiene configuradas múltiples unidades de medida, the system shall mostrar la equivalencia del stock disponible en cada una de las unidades configuradas, aplicando los factores de conversión definidos.
3. When el vendedor consulta un producto inactivo, the system shall indicar su estado de inactividad en el resultado de la consulta.
4. If el stock disponible del producto es cero o se encuentra por debajo del stock mínimo, the system shall reflejar dicha condición en el resultado de la consulta.
5. The system shall permitir la consulta de stock disponible de forma inmediata y actualizada, sirviendo como fuente única de verdad de inventario para los demás módulos del sistema.
