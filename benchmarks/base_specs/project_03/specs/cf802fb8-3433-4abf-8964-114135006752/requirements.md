# Requisitos: Catálogo de Productos con Unidades Flexibles

## Requisitos

### Requisito 1: Registro y administración de productos
**Objetivo:** Como Administrador/Encargado de sucursal, quiero registrar y administrar productos con código de barras, nombre, descripción y estado activo/inactivo, para mantener un catálogo centralizado y actualizado que sirva como fuente de verdad del negocio.

#### Criterios de Aceptación
1. When el administrador registra un nuevo producto, the system shall capturar y almacenar el código de barras, nombre, descripción y estado activo/inactivo del producto.
2. If el código de barras ingresado ya existe en el catálogo, the system shall rechazar el registro y notificar al administrador que el producto ya está registrado.
3. When el administrador modifica los datos de un producto existente, the system shall actualizar el registro preservando el historial transaccional asociado al producto.
4. The system shall permitir que un producto sea registrado únicamente con código de barras, nombre y estado activo como datos obligatorios.
5. The system shall mantener el estado activo/inactivo de cada producto como atributo editable en cualquier momento.

### Requisito 2: Gestión de categorías y subcategorías jerárquicas
**Objetivo:** Como Dueño de ferretería, quiero clasificar productos en categorías y subcategorías jerárquicas (ej. cementos, tuberías, tornillería, herramientas), para facilitar la búsqueda y el análisis posterior por línea de producto.

#### Criterios de Aceptación
1. When el administrador crea una categoría, the system shall almacenarla como nivel jerárquico superior de clasificación.
2. When el administrador crea una subcategoría, the system shall asociarla a una categoría padre existente.
3. When el administrador asigna una categoría o subcategoría a un producto, the system shall registrar dicha clasificación como atributo del producto.
4. If el administrador intenta eliminar una categoría o subcategoría que tiene productos asociados, the system shall impedir la eliminación y notificar que existen productos clasificados bajo ella.
5. The system shall permitir consultar productos filtrando por categoría o subcategoría.

### Requisito 3: Definición de unidad de medida base por producto
**Objetivo:** Como Administrador/Encargado de sucursal, quiero definir una unidad de medida base por producto (pieza, metro, kilo, galón), para estandarizar la referencia de cantidad del producto en el catálogo.

#### Criterios de Aceptación
1. When el administrador registra un producto, the system shall requerir la selección de una unidad de medida base entre las opciones pieza, metro, kilo y galón.
2. The system shall almacenar la unidad de medida base como atributo obligatorio e inmutable de referencia para cada producto.
3. When el sistema consulta un producto, the system shall presentar su unidad de medida base como referencia estándar de cantidad.

### Requisito 4: Configuración de presentaciones múltiples con factores de conversión
**Objetivo:** Como Administrador/Encargado de sucursal, quiero configurar presentaciones múltiples por producto (pieza, metro, kilo, galón, caja, paquete) con sus respectivos factores de conversión, para que el producto pueda ser vendido o manejado en distintas unidades equivalentes.

#### Criterios de Aceptación
1. When el administrador configura una presentación alternativa para un producto, the system shall permitir seleccionarla entre las opciones pieza, metro, kilo, galón, caja y paquete.
2. When el administrador define una presentación alternativa, the system shall requerir el factor de conversión que expresa la equivalencia entre dicha presentación y la unidad de medida base del producto.
3. If el administrador intenta configurar una presentación con factor de conversión igual a cero o negativo, the system shall rechazar la configuración y notificar que el factor debe ser un valor positivo.
4. The system shall permitir que un producto tenga múltiples presentaciones configuradas simultáneamente.
5. The system shall impedir que la unidad de medida base sea configurada como presentación duplicada de sí misma.

### Requisito 5: Configuración de precios de venta diferenciados por unidad de medida/presentación
**Objetivo:** Como Administrador/Encargado de sucursal, quiero configurar precios de venta diferenciados por unidad de medida y presentación, para reflejar el valor comercial de cada forma de venta del producto.

#### Criterios de Aceptación
1. When el administrador configura el precio de venta de un producto, the system shall permitir asignar un precio específico para cada unidad de medida y presentación configurada del producto.
2. When el administrador registra un producto, the system shall requerir al menos un precio de venta configurado para la unidad de medida base.
3. If el administrador intenta configurar un precio de venta con valor negativo o cero, the system shall rechazar la configuración y notificar que el precio debe ser un valor positivo.
4. When el administrador actualiza el precio de venta de una presentación, the system shall aplicar el nuevo precio a partir del momento de la actualización sin alterar precios históricos de transacciones previas.
5. The system shall permitir actualizar precios de venta de forma manual o mediante carga masiva desde plantilla Excel.

### Requisito 6: Búsqueda de productos por código de barras, nombre o categoría
**Objetivo:** Como Personal de mostrador, quiero consultar el catálogo por código de barras, nombre o categoría, para verificar disponibilidad y precio en segundos antes de atender al cliente.

#### Criterios de Aceptación
1. When el usuario ingresa un código de barras en la búsqueda, the system shall retornar el producto que coincida exactamente con dicho código.
2. When el usuario ingresa un término de nombre en la búsqueda, the system shall retornar los productos cuyo nombre contenga el término ingresado.
3. When el usuario selecciona una categoría o subcategoría en la búsqueda, the system shall retornar los productos clasificados bajo dicha categoría o subcategoría.
4. If la búsqueda no encuentra coincidencias, the system shall notificar al usuario que no existen productos que cumplan con el criterio ingresado.
5. The system shall retornar los resultados de búsqueda mostrando nombre, código de barras, presentaciones disponibles y precios de venta por presentación.

### Requisito 7: Carga masiva de productos y actualización de precios desde plantilla Excel
**Objetivo:** Como Administrador/Encargado de sucursal, quiero cargar masivamente productos y actualizar precios desde una plantilla Excel, para registrar y mantener el catálogo de forma eficiente sin captura manual producto por producto.

#### Criterios de Aceptación
1. When el administrador carga una plantilla Excel con productos nuevos, the system shall registrar cada producto de la plantilla en el catálogo con sus datos correspondientes.
2. When el administrador carga una plantilla Excel con actualización de precios, the system shall actualizar los precios de venta de los productos existentes que coincidan por código de barras.
3. If la plantilla Excel contiene productos con código de barras duplicado dentro del archivo, the system shall rechazar el registro de los duplicados y notificar al administrador las filas conflictivas.
4. If la plantilla Excel contiene filas con datos inválidos o incompletos, the system shall notificar al administrador las filas rechazadas sin interrumpir el procesamiento de las filas válidas.
5. If la plantilla Excel contiene un código de barras que ya existe en el catálogo durante una carga de productos nuevos, the system shall notificar el conflicto y no sobrescribir el producto existente salvo que la operación sea una actualización de precios.
6. The system shall validar que la plantilla Excel cumpla con el formato y las columnas esperadas antes de procesar la carga.

### Requisito 8: Desactivación lógica de productos descontinuados
**Objetivo:** Como Administrador/Encargado de sucursal, quiero desactivar productos descontinuados sin eliminar su historial transaccional, para retirarlos de la operación activa preservando la trazabilidad.

#### Criterios de Aceptación
1. When el administrador desactiva un producto, the system shall cambiar su estado a inactivo sin eliminar el registro del catálogo.
2. When un producto se encuentra en estado inactivo, the system shall excluirlo de las búsquedas y consultas operativas de disponibilidad y precio.
3. When un producto se encuentra en estado inactivo, the system shall conservar íntegro su historial transaccional y sus datos de registro para consulta posterior.
4. When el administrador reactiva un producto inactivo, the system shall restaurar su estado a activo y habilitarlo nuevamente para la operación.
5. The system shall permitir consultar productos inactivos de forma explícita para fines administrativos.

### Requisito 9: Consulta de disponibilidad y precio de un producto en tiempo real
**Objetivo:** Como Personal de mostrador, quiero consultar la disponibilidad y el precio de un producto en tiempo real, para atender al cliente con información actualizada sin demoras.

#### Criterios de Aceptación
1. When el usuario consulta un producto activo, the system shall retornar su información de disponibilidad y precio vigente de forma inmediata.
2. When el usuario consulta un producto, the system shall presentar el precio de venta correspondiente a cada presentación configurada del producto.
3. If el producto consultado se encuentra en estado inactivo, the system shall no retornar su información en consultas operativas de disponibilidad y precio.
4. The system shall retornar la información de disponibilidad y precio del producto basándose en los datos vigentes del catálogo al momento de la consulta.
