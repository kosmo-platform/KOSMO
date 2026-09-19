# Tareas: Catálogo de Productos con Unidades Flexibles

## Fase / Sprint 1: Configuración del Proyecto y Base de Datos

- [ ] **T-01 Configurar infraestructura backend FastAPI** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Crear el archivo `src/backend/pyproject.toml` con las dependencias FastAPI, SQLAlchemy async, Pydantic, python-multipart y openpyxl, verificando que el proyecto se pueda instalar con `uv sync`.
  - [ ] Crear el archivo `src/backend/backend/__init__.py` vacío para marcar el paquete backend.
  - [ ] Crear el archivo `src/backend/backend/database.py` con la configuración de `AsyncSession`, el engine async y la función `get_db()` como dependency, verificando que la conexión a la base de datos se establezca correctamente.
  - [ ] Crear el archivo `src/backend/backend/main.py` que inicialice la aplicación FastAPI, registre el router de catálogo y ejecute el `create_all` de los modelos al arrancar, verificando que la app responda en `/docs`.
  - [ ] Crear el paquete `src/backend/backend/catalogo_productos/` con su `__init__.py` vacío.

- [ ] **T-02 Configurar infraestructura frontend React/Vite** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Crear los archivos de configuración `package.json`, `vite.config.ts`, `tsconfig.json`, `tailwind.config.js`, `postcss.config.js` e `index.html` en `src/frontend/`, verificando que `npm run dev` levante la app sin errores.
  - [ ] Crear `src/frontend/src/main.tsx`, `src/frontend/src/App.tsx` e `src/frontend/src/index.css` con el router base y estilos Tailwind, verificando que la página raíz renderice.
  - [ ] Crear `src/frontend/src/api/client.ts` con la instancia de fetch/axios apuntando al backend y `src/frontend/src/api/catalogo.ts` con las funciones de llamada a los endpoints del catálogo, verificando que se pueda hacer una petición de prueba al backend.

- [ ] **T-03 Definir modelos ORM de entidades** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5)
  - [ ] Crear en `src/backend/backend/catalogo_productos/models.py` la entidad `UnidadMedida` con atributos `id`, `codigo` (unique), `nombre` y `es_base`, verificando que se generen las tablas en la BD.
  - [ ] Crear en `models.py` la entidad `Categoria` con atributos `id`, `nombre`, `categoria_padre_id` (FK self-referencial opcional) y `created_at`, verificando la relación jerárquica padre-hijo.
  - [ ] Crear en `models.py` la entidad `Producto` con atributos `id`, `codigo_barras` (unique), `nombre`, `descripcion` (opcional), `activo` (default True), `categoria_id` (FK), `unidad_medida_base_id` (FK), `created_at` y `updated_at`, verificando las relaciones con `Categoria` y `UnidadMedida`.
  - [ ] Crear en `models.py` la entidad `Presentacion` con atributos `id`, `producto_id` (FK), `unidad_medida_id` (FK) y `factor_conversion` (float), verificando la relación de composición con `Producto`.
  - [ ] Crear en `models.py` la entidad `PrecioVenta` con atributos `id`, `producto_id` (FK), `presentacion_id` (FK), `precio` (float), `vigente_desde` (datetime) y `created_at`, verificando la relación con `Presentacion`.
  - [ ] Ejecutar la migración/creación de tablas y verificar que las 5 entidades se materialicen correctamente en la base de datos.

- [ ] **T-04 Definir schemas Pydantic de entrada/salida** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Crear en `src/backend/backend/catalogo_productos/schemas.py` los schemas `ProductoCreate` (con `codigo_barras`, `nombre`, `descripcion` opcional, `activo`, `categoria_id`, `unidad_medida_base_id`, `precio_base`) y `ProductoUpdate`, verificando validaciones de campos obligatorios.
  - [ ] Crear en `schemas.py` los schemas `CategoriaCreate`, `CategoriaOut`, `UnidadMedidaOut`, `PresentacionCreate`, `PresentacionOut`, `PrecioCreate`, `PrecioVentaOut`, `PresentacionPrecioOut`, `ProductoOut` y `ProductoConsultaOut`, verificando que serialicen correctamente las relaciones anidadas.
  - [ ] Crear en `schemas.py` los schemas `CargaResultado` (con `filas_procesadas`, `filas_rechazadas`, `errores`) y `ErrorFila`, verificando la estructura de respuesta de carga masiva.
  - [ ] Añadir validadores Pydantic que rechacen `factor_conversion <= 0` en `PresentacionCreate` y `precio <= 0` en `PrecioCreate`, verificando que se devuelva error 422 con mensaje claro.

## Fase / Sprint 2: Repositorios y Servicios Backend

- [ ] **T-05 Implementar ProductoRepository** (Cubre Req 1, Req 6, Req 8, Req 9)
  - [ ] Crear en `src/backend/backend/catalogo_productos/services.py` la clase `ProductoRepository` con métodos `get_by_codigo_barras(codigo)`, `get_by_id(producto_id)`, `list_activos()` y `list_inactivos()`, verificando que cada método retorne los objetos `Producto` correctos.
  - [ ] Implementar en `ProductoRepository` el método `search(termino, categoria_id)` que filtre por coincidencia de nombre (LIKE) y/o categoría, verificando que retorne solo productos activos por defecto.
  - [ ] Implementar en `ProductoRepository` los métodos `create(producto)`, `update(producto)` y `set_estado(producto_id, activo)`, verificando que persistan correctamente en la BD y que `set_estado` no elimine el registro.

- [ ] **T-06 Implementar CategoriaRepository** (Cubre Req 2)
  - [ ] Crear en `services.py` la clase `CategoriaRepository` con métodos `get_by_id(categoria_id)`, `list_raices()`, `list_subcategorias(padre_id)`, `create(categoria)` y `delete(categoria_id)`, verificando la correcta persistencia de categorías jerárquicas.
  - [ ] Implementar en `CategoriaRepository` el método `count_productos(categoria_id)` que cuente productos asociados a una categoría, verificando que retorne el número correcto.

- [ ] **T-07 Implementar ProductoService** (Cubre Req 1, Req 3, Req 6, Req 8, Req 9)
  - [ ] Implementar en `services.py` la clase `ProductoService` con el método `registrar_producto(data: ProductoCreate)` que valide código de barras único (rechazando duplicados con notificación), cree el `Producto`, cree la `Presentacion` base y configure el `PrecioVenta` base, verificando el flujo completo de registro.
  - [ ] Implementar en `ProductoService` el método `actualizar_producto(producto_id, data: ProductoUpdate)` que actualice nombre, descripción, categoría y estado preservando el historial, verificando que no se alteren transacciones previas.
  - [ ] Implementar en `ProductoService` los métodos `desactivar_producto(producto_id)` y `reactivar_producto(producto_id)` que cambien el estado `activo` sin eliminar el registro, verificando que el producto inactivo quede excluido de búsquedas operativas.
  - [ ] Implementar en `ProductoService` el método `buscar_productos(termino, categoria_id, incluir_inactivos=False)` que delegue en `ProductoRepository.search` y retorne `list[ProductoOut]` con presentaciones y precios, verificando que los inactivos solo aparezcan con `incluir_inactivos=True`.
  - [ ] Implementar en `ProductoService` el método `consultar_disponibilidad_precio(producto_id)` que retorne `ProductoConsultaOut` con presentaciones y precios vigentes, lanzando error si el producto está inactivo, verificando la respuesta en tiempo real.

- [ ] **T-08 Implementar CategoriaService** (Cubre Req 2)
  - [ ] Implementar en `services.py` la clase `CategoriaService` con los métodos `crear_categoria(data)`, `crear_subcategoria(padre_id, data)`, `listar_categorias()` y `eliminar_categoria(categoria_id)`, verificando que la eliminación se bloquee si `count_productos > 0` con notificación de productos asociados.
  - [ ] Verificar que `listar_categorias()` retorne la estructura jerárquica completa (raíces con sus subcategorías) como `list[CategoriaOut]`.

- [ ] **T-09 Implementar PresentacionPrecioService** (Cubre Req 4, Req 5)
  - [ ] Implementar en `services.py` la clase `PresentacionPrecioService` con el método `configurar_presentacion(producto_id, data: PresentacionCreate)` que valide factor de conversión positivo y que la unidad de medida no duplique la base, verificando que se rechacen configuraciones inválidas.
  - [ ] Implementar en `PresentacionPrecioService` el método `configurar_precio(producto_id, data: PrecioCreate)` que valide precio positivo y cree el `PrecioVenta` con `vigente_desde` = ahora, verificando la persistencia.
  - [ ] Implementar en `PresentacionPrecioService` el método `actualizar_precio(producto_id, presentacion_id, precio)` que cree un nuevo `PrecioVenta` con `vigente_desde` actual sin modificar registros históricos, verificando que el precio histórico permanezca intacto.
  - [ ] Implementar en `PresentacionPrecioService` el método `listar_presentaciones_precios(producto_id)` que retorne `list[PresentacionPrecioOut]` con todas las presentaciones y su precio vigente, verificando la respuesta completa.

- [ ] **T-10 Implementar CargaMasivaService** (Cubre Req 7)
  - [ ] Implementar en `services.py` la clase `CargaMasivaService` con el método `validar_plantilla(archivo)` que verifique que el archivo Excel tenga las columnas esperadas (código_barras, nombre, descripción, categoría, unidad_medida_base, precio), retornando `PlantillaValidacion`, verificando el rechazo de formatos inválidos.
  - [ ] Implementar el método `cargar_productos_excel(archivo)` que procese fila por fila, registre productos nuevos, detecte códigos duplicados dentro del archivo y códigos ya existentes en catálogo (sin sobrescribir), acumulando errores por fila y retornando `CargaResultado`, verificando que las filas válidas se procesen y las inválidas se reporten sin interrumpir el flujo.
  - [ ] Implementar el método `actualizar_precios_excel(archivo)` que actualice precios de productos existentes por código de barras, reportando filas sin coincidencia, retornando `CargaResultado`, verificando que solo se actualicen precios de productos existentes.

- [ ] **T-11 Implementar CatalogoRouter (endpoints REST)** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Crear en `src/backend/backend/catalogo_productos/routes.py` el router con endpoints `POST /productos`, `GET /productos`, `GET /productos/{producto_id}`, `PATCH /productos/{producto_id}` y `PATCH /productos/{producto_id}/estado`, delegando en `ProductoService`, verificando cada endpoint con pruebas HTTP.
  - [ ] Añadir al router los endpoints `GET /productos/buscar` y `GET /productos/{producto_id}/consulta`, delegando en `ProductoService.buscar_productos` y `consultar_disponibilidad_precio`, verificando que los inactivos no se retornen en consultas operativas.
  - [ ] Añadir al router los endpoints `POST /categorias`, `POST /categorias/{padre_id}/subcategorias`, `DELETE /categorias/{categoria_id}` y `GET /categorias`, delegando en `CategoriaService`, verificando el bloqueo de eliminación con productos asociados.
  - [ ] Añadir al router los endpoints `POST /productos/{producto_id}/presentaciones`, `POST /productos/{producto_id}/precios`, `PATCH /productos/{producto_id}/precios/{presentacion_id}` y `GET /productos/{producto_id}/presentaciones-precios`, delegando en `PresentacionPrecioService`, verificando validaciones de factor y precio.
  - [ ] Añadir al router los endpoints `POST /carga/productos` y `POST /carga/precios` (multipart upload), delegando en `CargaMasivaService`, verificando la respuesta `CargaResultado` con filas procesadas y errores.
  - [ ] Registrar el router en `main.py` y verificar que todos los endpoints respondan correctamente en `/docs`.

## Fase / Sprint 3: Frontend - Tipos, API y Componentes

- [ ] **T-12 Definir tipos TypeScript del catálogo** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Crear en `src/frontend/src/types/catalogo.ts` las interfaces `Producto`, `ProductoCreate`, `Categoria`, `UnidadMedida`, `Presentacion`, `PrecioVenta`, `PresentacionPrecio`, `CargaResultado` y `ErrorFila`, verificando que reflejen fielmente los schemas del backend.
  - [ ] Verificar que las interfaces TypeScript compilen sin errores con `tsc --noEmit`.

- [ ] **T-13 Implementar capa API del frontend** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Completar en `src/frontend/src/api/catalogo.ts` las funciones `getProductos`, `getProducto`, `createProducto`, `updateProducto`, `setEstadoProducto`, `buscarProductos` y `consultarProducto`, verificando que cada una llame al endpoint correcto del backend.
  - [ ] Añadir en `catalogo.ts` las funciones `getCategorias`, `createCategoria`, `createSubcategoria`, `deleteCategoria`, `configurarPresentacion`, `configurarPrecio`, `actualizarPrecio`, `getPresentacionesPrecios`, `cargarProductosExcel` y `actualizarPreciosExcel`, verificando el manejo de errores HTTP.

- [ ] **T-14 Implementar componente ProductForm** (Cubre Req 1, Req 3, Req 5)
  - [ ] Crear en `src/frontend/src/components/ProductForm.tsx` el formulario de registro/edición de producto con campos código de barras, nombre, descripción, categoría (select jerárquico), unidad de medida base (select de pieza/metro/kilo/galón) y precio base, verificando que valide campos obligatorios y muestre error de código duplicado.
  - [ ] Verificar que el formulario envíe `ProductoCreate` al backend y maneje la respuesta de éxito/error mostrando notificaciones claras.

- [ ] **T-15 Implementar componente ProductTable** (Cubre Req 1, Req 6, Req 8)
  - [ ] Crear en `src/frontend/src/components/ProductTable.tsx` la tabla de productos que muestre nombre, código de barras, categoría, unidad base, presentaciones/precios y estado, con acciones de editar, desactivar/reactivar, verificando que los inactivos se muestren solo en modo administrativo.
  - [ ] Verificar que la tabla permita alternar el estado activo/inactivo del producto y refresque los datos tras cada acción.

- [ ] **T-16 Implementar componente CategoryTree** (Cubre Req 2)
  - [ ] Crear en `src/frontend/src/components/CategoryTree.tsx` el árbol jerárquico de categorías y subcategorías con acciones de crear categoría, crear subcategoría y eliminar, verificando que la eliminación muestre error si hay productos asociados.
  - [ ] Verificar que el árbol permita seleccionar una categoría para filtrar productos.

- [ ] **T-17 Implementar componentes PresentationForm y PriceForm** (Cubre Req 4, Req 5)
  - [ ] Crear en `src/frontend/src/components/PresentationForm.tsx` el formulario para configurar presentaciones alternativas con select de unidad de medida (pieza, metro, kilo, galón, caja, paquete) y campo de factor de conversión, verificando la validación de factor positivo y no-duplicación de la unidad base.
  - [ ] Crear en `src/frontend/src/components/PriceForm.tsx` el formulario para configurar/actualizar precios por presentación, verificando la validación de precio positivo y que muestre el precio vigente actual.
  - [ ] Verificar que ambos formularios envíen correctamente los datos al backend y muestren confirmación de éxito.

- [ ] **T-18 Implementar componente ExcelUpload** (Cubre Req 7)
  - [ ] Crear en `src/frontend/src/components/ExcelUpload.tsx` el componente de carga de archivo Excel con selector de tipo de operación (cargar productos o actualizar precios), verificando que envíe el archivo al endpoint correcto.
  - [ ] Verificar que el componente muestre el resultado de la carga (`CargaResultado`) con filas procesadas, rechazadas y lista de errores por fila.

- [ ] **T-19 Implementar componente SearchBar** (Cubre Req 6)
  - [ ] Crear en `src/frontend/src/components/SearchBar.tsx` la barra de búsqueda con campo de texto (para código de barras o nombre) y selector de categoría, verificando que dispare la búsqueda al backend.
  - [ ] Verificar que muestre notificación "no existen productos" cuando no haya coincidencias.

## Fase / Sprint 4: Frontend - Páginas e Integración

- [ ] **T-20 Implementar página ProductosPage** (Cubre Req 1, Req 3, Req 4, Req 5, Req 6, Req 8)
  - [ ] Crear en `src/frontend/src/pages/ProductosPage.tsx` la página principal de gestión de productos que integre `SearchBar`, `ProductTable`, `ProductForm`, `PresentationForm` y `PriceForm`, verificando el flujo completo de registro, edición, configuración de presentaciones/precios y desactivación.
  - [ ] Verificar que la página cargue la lista de productos activos por defecto y permita alternar a vista de inactivos para fines administrativos.

- [ ] **T-21 Implementar página CategoriasPage** (Cubre Req 2)
  - [ ] Crear en `src/frontend/src/pages/CategoriasPage.tsx` la página de gestión de categorías que integre `CategoryTree`, verificando el flujo de creación de categorías/subcategorías y eliminación con validación de productos asociados.

- [ ] **T-22 Implementar página CargaMasivaPage** (Cubre Req 7)
  - [ ] Crear en `src/frontend/src/pages/CargaMasivaPage.tsx` la página de carga masiva que integre `ExcelUpload`, verificando que muestre instrucciones de formato de plantilla y los resultados de procesamiento con errores por fila.

- [ ] **T-23 Implementar página ConsultaProductoPage** (Cubre Req 6, Req 9)
  - [ ] Crear en `src/frontend/src/pages/ConsultaProductoPage.tsx` la página de consulta rápida para personal de mostrador con `SearchBar` y tarjeta de detalle que muestre nombre, código de barras, presentaciones disponibles y precios por presentación, verificando que los productos inactivos no aparezcan en esta consulta operativa.
  - [ ] Verificar que la consulta retorne información en tiempo real desde el backend y muestre notificación cuando no existan coincidencias.

- [ ] **T-24 Integrar rutas y navegación en App.tsx** (Cubre Req 1, Req 2, Req 6, Req 7, Req 8, Req 9)
  - [ ] Configurar en `src/frontend/src/App.tsx` las rutas para `ProductosPage`, `CategoriasPage`, `CargaMasivaPage` y `ConsultaProductoPage` con navegación lateral, verificando que todas las páginas sean accesibles desde la UI.
  - [ ] Verificar la navegación completa entre páginas y que cada página consuma correctamente los endpoints del backend.

## Fase / Sprint 5: Pruebas Integrales y Validación de Requisitos

- [ ] **T-25 Pruebas de integración backend** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Escribir y ejecutar pruebas de integración para el registro de producto con código de barras duplicado (debe rechazarse con notificación), verificación de campos obligatorios y edición preservando historial.
  - [ ] Escribir y ejecutar pruebas para creación de categorías/subcategorías jerárquicas y bloqueo de eliminación cuando hay productos asociados.
  - [ ] Escribir y ejecutar pruebas para configuración de presentaciones (factor positivo, no duplicar unidad base) y precios (positivos, histórico preservado al actualizar).
  - [ ] Escribir y ejecutar pruebas para búsqueda por código de barras exacto, nombre (contiene) y categoría, incluyendo el caso de "sin coincidencias".
  - [ ] Escribir y ejecutar pruebas para carga masiva Excel con duplicados internos, filas inválidas y códigos existentes (sin sobrescribir en carga de productos).
  - [ ] Escribir y ejecutar pruebas para desactivación/reactivación lógica y exclusión de inactivos en consultas operativas.
  - [ ] Escribir y ejecutar pruebas de consulta de disponibilidad/precio en tiempo real para productos activos e inactivos.

- [ ] **T-26 Pruebas end-to-end frontend-backend** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8, Req 9)
  - [ ] Ejecutar flujo completo de registro de producto desde `ProductForm` verificando persistencia en BD y visualización en `ProductTable`.
  - [ ] Ejecutar flujo de configuración de presentaciones y precios desde la UI verificando que se reflejen en la consulta de producto.
  - [ ] Ejecutar flujo de búsqueda por código de barras, nombre y categoría desde `SearchBar` verificando resultados correctos.
  - [ ] Ejecutar flujo de carga masiva Excel desde `CargaMasivaPage` verificando el reporte de filas procesadas/rechazadas.
  - [ ] Ejecutar flujo de desactivación de producto y verificar que desaparezca de la consulta operativa pero permanezca en la vista administrativa.
  - [ ] Ejecutar flujo de consulta rápida desde `ConsultaProductoPage` verificando respuesta inmediata con precios por presentación.
