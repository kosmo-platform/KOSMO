# Tareas: Catálogo de Productos e Inventario

## Fase / Sprint 1: Configuración del Proyecto y Entidades Base

- [ ] **T-01 Configuración del Backend FastAPI** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8)
  - [ ] Crear el archivo `src/backend/pyproject.toml` con las dependencias FastAPI, SQLAlchemy, Pydantic, python-multipart y openpyxl, y generar `uv.lock` ejecutando `uv lock`.
  - [ ] Crear `src/backend/backend/__init__.py` y `src/backend/backend/main.py` con la instancia de FastAPI, configuración de CORS y registro de los routers del módulo `catalogo_productos`.
  - [ ] Crear `src/backend/backend/database.py` con la configuración de la sesión SQLAlchemy, el engine de base de datos y la función `get_db()` como dependencia.
  - [ ] Crear el paquete `src/backend/backend/catalogo_productos/__init__.py` vacío para inicializar el submódulo.

- [ ] **T-02 Configuración del Frontend React + Vite** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8)
  - [ ] Crear `src/frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `tailwind.config.js`, `postcss.config.js` e `index.html` con las dependencias React, TypeScript, TailwindCSS y Vite configuradas.
  - [ ] Crear `src/frontend/src/main.tsx`, `src/frontend/src/App.tsx` y `src/frontend/src/index.css` con el montaje de React, la configuración de rutas hacia las páginas del módulo y los estilos base de Tailwind.
  - [ ] Crear `src/frontend/src/api/client.ts` con la configuración del cliente HTTP (fetch/axios) apuntando a la base URL del backend y funciones genéricas de petición.
  - [ ] Crear `src/frontend/src/types/catalogo.ts` con las interfaces TypeScript para `Categoria`, `Producto`, `ProductoCreate`, `ProductoUpdate`, `ProductoOut`, `UnidadMedidaProducto`, `EquivalenciaOut`, `AjusteCreate`, `AjusteOut` e `ImportacionResult`.

- [ ] **T-03 Definición de Modelos ORM (Entidades)** (Cubre Req 1, Req 2, Req 3, Req 5, Req 6)
  - [ ] Crear en `src/backend/backend/catalogo_productos/models.py` la entidad `Categoria` con atributos `id: int (PK)`, `nombre: str (unique)`, `descripcion: str (optional)`, `activa: bool = True` y `created_at: datetime`.
  - [ ] Crear en el mismo archivo la entidad `Producto` con atributos `id: int (PK)`, `codigo: str (unique)`, `nombre: str`, `descripcion: str (optional)`, `marca: str (optional)`, `categoria_id: int (FK -> Categoria)`, `unidad_base: str`, `precio_compra: float`, `precio_venta: float`, `stock_minimo: float`, `activo: bool = True`, `created_at: datetime` y `updated_at: datetime`, incluyendo el método `es_bajo_stock() -> bool`.
  - [ ] Crear la entidad `UnidadMedidaProducto` con atributos `id: int (PK)`, `producto_id: int (FK -> Producto)`, `unidad: str`, `factor_conversion: float` y `es_base: bool = False`, con relación de composición hacia `Producto`.
  - [ ] Crear la entidad `StockProducto` con atributos `id: int (PK)`, `producto_id: int (FK -> Producto, unique)`, `stock_disponible: float`, `stock_inicial: float` y `updated_at: datetime`, incluyendo el método `aplicar_ajuste(nuevo_stock: float) -> None`.
  - [ ] Crear la entidad `AjusteInventario` con atributos `id: int (PK)`, `producto_id: int (FK -> Producto)`, `motivo: str`, `stock_anterior: float`, `stock_nuevo: float` y `fecha: datetime`, con relación de composición hacia `Producto`.
  - [ ] Definir las relaciones SQLAlchemy entre `Producto` y `Categoria` (agregación), `Producto` y `UnidadMedidaProducto` (composición), `Producto` y `StockProducto` (composición uno-a-uno), y `Producto` y `AjusteInventario` (composición).

## Fase / Sprint 2: Schemas Pydantic y Servicios de Categorías

- [ ] **T-04 Definición de Schemas Pydantic** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7)
  - [ ] Crear en `src/backend/backend/catalogo_productos/schemas.py` los schemas `CategoriaCreate` (nombre: str, descripcion: str optional), `CategoriaUpdate` (nombre: str optional, descripcion: str optional) y `CategoriaOut` (id, nombre, descripcion optional, activa: bool, total_productos: int).
  - [ ] Crear los schemas `ProductoCreate` (nombre, codigo, categoria_id, unidad_base, precio_compra, precio_venta, stock_inicial, stock_minimo, unidades_alternativas: list[UnidadAltCreate]), `ProductoUpdate` (todos los campos opcionales) y `ProductoOut` (id, codigo, nombre, categoria_id, unidad_base, precio_compra, precio_venta, stock_disponible, stock_minimo, activo, equivalencias: list[EquivalenciaOut]).
  - [ ] Crear los schemas `AjusteCreate` (producto_id, motivo, stock_nuevo) y `AjusteOut` (id, producto_id, motivo, stock_anterior, stock_nuevo, fecha).
  - [ ] Crear el schema `ImportacionResult` (total_filas, productos_cargados, productos_actualizados, errores: list[ErrorFila]) y el schema auxiliar `ErrorFila`.
  - [ ] Crear los schemas auxiliares `UnidadAltCreate` (unidad, factor_conversion) y `EquivalenciaOut` (unidad, cantidad_equivalente) para soportar unidades alternativas y equivalencias de stock.

- [ ] **T-05 Servicio de Categorías (CategoriaService)** (Cubre Req 2)
  - [ ] Implementar en `src/backend/backend/catalogo_productos/services.py` la clase `CategoriaService` con el método `crear_categoria(data: CategoriaCreate) -> CategoriaOut` que valide nombre único y persista la categoría con `activa=True`.
  - [ ] Implementar el método `actualizar_categoria(id: int, data: CategoriaUpdate) -> CategoriaOut` que actualice nombre y descripción de la categoría existente.
  - [ ] Implementar el método `eliminar_categoria(id: int) -> None` que verifique si la categoría tiene productos asignados y lance error 400 si los tiene (Req 2 CA2), o elimine la categoría si no tiene productos.
  - [ ] Implementar el método `listar_categorias() -> list[CategoriaOut]` que retorne todas las categorías con su `total_productos` calculado.
  - [ ] Implementar el método `listar_productos_por_categoria(categoria_id: int) -> list[ProductoOut]` que consulte los productos asociados a la categoría especificada.

## Fase / Sprint 3: Servicio de Productos y Unidades de Medida

- [ ] **T-06 Servicio de Productos - Creación y Validación** (Cubre Req 1, Req 3, Req 4, Req 5)
  - [ ] Implementar en `services.py` la clase `ProductoService` con el método `crear_producto(data: ProductoCreate) -> ProductoOut` que valide campos obligatorios (nombre, codigo, categoria_id, unidad_base, precio_compra, precio_venta), verifique unicidad de `codigo`, y cree el `Producto`, su `StockProducto` con `stock_inicial` y `stock_disponible`, y sus `UnidadMedidaProducto` asociadas.
  - [ ] Implementar validación de que `precio_venta > 0` y `precio_compra >= 0`, rechazando con error 422 si el precio de venta es menor o igual a cero (Req 4 CA2).
  - [ ] Implementar validación de que cada unidad alternativa en `unidades_alternativas` tenga `factor_conversion > 0`, rechazando la configuración si falta el factor (Req 3 CA4).
  - [ ] Implementar validación de que la `unidad_base` esté dentro de las opciones permitidas: unidad, metro, kilo, caja, galón, y que el total de unidades (base + alternativas) no exceda cinco (Req 3 CA5).
  - [ ] Implementar el método `buscar_por_codigo(codigo: str) -> ProductoOut | None` para verificar duplicados y soportar búsqueda por código.

- [ ] **T-07 Servicio de Productos - Actualización, Desactivación y Listado** (Cubre Req 1, Req 4)
  - [ ] Implementar el método `actualizar_producto(id: int, data: ProductoUpdate) -> ProductoOut` que actualice los campos opcionales (nombre, descripcion, marca, categoria_id, precio_compra, precio_venta, stock_minimo, activo) sin afectar el stock ni las unidades de medida (Req 4 CA5).
  - [ ] Implementar el método `desactivar_producto(id: int) -> ProductoOut` que cambie `activo` a `False` sin eliminar el registro histórico (Req 1 CA4).
  - [ ] Implementar el método `listar_productos(categoria_id: int | None = None, activo: bool | None = None) -> list[ProductoOut]` con filtros opcionales por categoría y estado de activación.
  - [ ] Implementar el método `obtener_producto(id: int) -> ProductoOut` que retorne el detalle completo del producto incluyendo stock disponible y equivalencias.

- [ ] **T-08 Servicio de Productos - Consulta de Stock y Equivalencias** (Cubre Req 3, Req 5, Req 8)
  - [ ] Implementar el método `consultar_stock(id: int) -> StockConsultaOut` que retorne el stock disponible en tiempo real expresado en la unidad base (Req 5 CA2, Req 8 CA1).
  - [ ] Implementar la lógica de cálculo de equivalencias que convierta el stock disponible a cada unidad de medida configurada aplicando el `factor_conversion` (Req 3 CA3, Req 8 CA2).
  - [ ] Implementar la lógica para reflejar en la consulta si el producto está inactivo (Req 8 CA3) y si el stock está por debajo del mínimo o es cero (Req 5 CA4, Req 8 CA4), sin generar alertas automáticas.
  - [ ] Implementar el método `es_bajo_stock()` en el modelo `Producto` comparando `stock_disponible` contra `stock_minimo`.

## Fase / Sprint 4: Servicio de Inventario y Ajustes Manuales

- [ ] **T-09 Servicio de Inventario (InventarioService)** (Cubre Req 5, Req 6)
  - [ ] Implementar en `services.py` la clase `InventarioService` con el método `obtener_stock(producto_id: int) -> StockProducto` que consulte el registro de stock del producto.
  - [ ] Implementar el método `aplicar_ajuste(data: AjusteCreate) -> AjusteOut` que valide que `stock_nuevo >= 0` (rechazando con error 422 si es negativo, Req 6 CA3), requiera el `motivo` (conteo físico o merma, Req 6 CA2), y actualice el `stock_disponible` del `StockProducto` de forma inmediata (Req 6 CA1, CA4).
  - [ ] Implementar el método `aplicar_ajuste` para que registre un `AjusteInventario` con `stock_anterior`, `stock_nuevo`, `motivo` y `fecha`, sin afectar precios ni unidades de medida (Req 6 CA5).
  - [ ] Implementar el método `listar_ajustes(producto_id: int | None = None) -> list[AjusteOut]` que liste los ajustes registrados, filtrables por producto.

## Fase / Sprint 5: Servicio de Importación desde Plantilla

- [ ] **T-10 Servicio de Importación (ImportacionService)** (Cubre Req 7)
  - [ ] Implementar en `services.py` la clase `ImportacionService` con el método `validar_fila(fila: dict) -> list[str]` que valide cada fila de la plantilla verificando campos obligatorios, formato de precios, unidades de medida válidas y factores de conversión (Req 7 CA2).
  - [ ] Implementar el método `importar_catalogo(archivo: UploadFile, regla_actualizacion: str) -> ImportacionResult` que lea el archivo de hoja de cálculo (XLSX) usando openpyxl, procese fila por fila, y cargue productos con su información descriptiva, categoría, precios, unidades de medida y stock inicial (Req 7 CA1).
  - [ ] Implementar la lógica de regla de actualización: si `regla_actualizacion == "actualizar"`, actualizar productos existentes por código; si es `"rechazar"`, rechazar filas con productos ya existentes (Req 7 CA4).
  - [ ] Implementar el método `cargar_precios_masivos(archivo: UploadFile) -> ImportacionResult` que actualice solo los precios de compra y venta de productos existentes según la plantilla, sin tocar stock ni unidades (Req 7 CA5, Req 4 CA4).
  - [ ] Implementar la recopilación de errores por fila en `ImportacionResult.errores` para reportar registros inválidos sin cargarlos (Req 7 CA2).

## Fase / Sprint 6: Routers (Controladores) del Backend

- [ ] **T-11 Router de Categorías (CategoriaRouter)** (Cubre Req 2)
  - [ ] Crear en `src/backend/backend/catalogo_productos/routes.py` el router de categorías con endpoint `POST /api/categorias` que invoque `CategoriaService.crear_categoria`.
  - [ ] Agregar endpoint `GET /api/categorias` que invoque `CategoriaService.listar_categorias`.
  - [ ] Agregar endpoint `PUT /api/categorias/{id}` que invoque `CategoriaService.actualizar_categoria`.
  - [ ] Agregar endpoint `DELETE /api/categorias/{id}` que invoque `CategoriaService.eliminar_categoria` y retorne 400 si la categoría tiene productos asignados.
  - [ ] Agregar endpoint `GET /api/categorias/{id}/productos` que invoque `CategoriaService.listar_productos_por_categoria`.

- [ ] **T-12 Router de Productos (ProductoRouter)** (Cubre Req 1, Req 3, Req 4, Req 5, Req 8)
  - [ ] Crear en `routes.py` el router de productos con endpoint `POST /api/productos` que invoque `ProductoService.crear_producto`.
  - [ ] Agregar endpoint `GET /api/productos` con query params opcionales `categoria_id` y `activo` que invoque `ProductoService.listar_productos`.
  - [ ] Agregar endpoint `GET /api/productos/{id}` que invoque `ProductoService.obtener_producto`.
  - [ ] Agregar endpoint `PUT /api/productos/{id}` que invoque `ProductoService.actualizar_producto`.
  - [ ] Agregar endpoint `PATCH /api/productos/{id}/desactivar` que invoque `ProductoService.desactivar_producto`.
  - [ ] Agregar endpoint `GET /api/productos/{id}/stock` que invoque `ProductoService.consultar_stock`.
  - [ ] Agregar endpoint `GET /api/productos/{id}/equivalencias` que retorne las equivalencias de stock en cada unidad configurada.

- [ ] **T-13 Router de Inventario y Ajustes (InventarioRouter)** (Cubre Req 6)
  - [ ] Crear en `routes.py` el router de inventario con endpoint `POST /api/inventario/ajustes` que invoque `InventarioService.aplicar_ajuste`.
  - [ ] Agregar endpoint `GET /api/inventario/ajustes` que invoque `InventarioService.listar_ajustes` sin filtro.
  - [ ] Agregar endpoint `GET /api/inventario/ajustes?producto_id={id}` que invoque `InventarioService.listar_ajustes` con filtro por producto.

- [ ] **T-14 Router de Importación (ImportacionRouter)** (Cubre Req 7)
  - [ ] Crear en `routes.py` el router de importación con endpoint `POST /api/importacion/catalogo` que reciba el archivo subido y la regla de actualización, e invoque `ImportacionService.importar_catalogo`.
  - [ ] Agregar endpoint `POST /api/importacion/precios` que reciba el archivo subido e invoque `ImportacionService.cargar_precios_masivos`.

## Fase / Sprint 7: Frontend - Páginas y Componentes de Categorías y Productos

- [ ] **T-15 Página de Categorías (CategoriasPage)** (Cubre Req 2)
  - [ ] Crear `src/frontend/src/pages/CategoriasPage.tsx` que liste las categorías obtenidas de `GET /api/categorias`, mostrando nombre, descripción y total de productos.
  - [ ] Crear `src/frontend/src/components/CategoriaForm.tsx` con formulario para crear y editar categorías (nombre y descripción), conectado a `POST /api/categorias` y `PUT /api/categorias/{id}`.
  - [ ] Implementar en `CategoriasPage.tsx` la acción de eliminar categoría vía `DELETE /api/categorias/{id}`, mostrando mensaje de error si la categoría tiene productos asignados.

- [ ] **T-16 Página de Productos (ProductosPage)** (Cubre Req 1, Req 3, Req 4, Req 5)
  - [ ] Crear `src/frontend/src/pages/ProductosPage.tsx` que liste los productos obtenidos de `GET /api/productos`, con filtros por categoría y estado de activación.
  - [ ] Crear `src/frontend/src/components/ProductoForm.tsx` con formulario de creación/edición que incluya campos de nombre, código, categoría (dropdown), unidad base (dropdown: unidad, metro, kilo, caja, galón), precios de compra/venta, stock inicial, stock mínimo y unidades alternativas dinámicas con su factor de conversión.
  - [ ] Implementar en `ProductoForm.tsx` la validación de campos obligatorios y de precio de venta > 0, mostrando errores de validación del backend.
  - [ ] Crear `src/frontend/src/components/ProductoList.tsx` que renderice la tabla de productos con columnas de código, nombre, categoría, unidad base, precio venta, stock disponible y estado, con acciones de editar y desactivar.
  - [ ] Implementar en `ProductosPage.tsx` la acción de desactivar producto vía `PATCH /api/productos/{id}/desactivar` y la acción de editar vía `PUT /api/productos/{id}`.

## Fase / Sprint 8: Frontend - Inventario, Stock y Consulta de Equivalencias

- [ ] **T-17 Página de Inventario (InventarioPage)** (Cubre Req 5, Req 6, Req 8)
  - [ ] Crear `src/frontend/src/pages/InventarioPage.tsx` que muestre el listado de productos con su stock disponible en tiempo real, stock mínimo y estado de bajo stock (obtenido de `GET /api/productos`).
  - [ ] Crear `src/frontend/src/components/StockBadge.tsx` que renderice visualmente el estado del stock (verde si OK, amarillo si bajo stock, rojo si cero) basado en la comparación de `stock_disponible` vs `stock_minimo`.
  - [ ] Crear `src/frontend/src/components/AjusteInventarioModal.tsx` con modal para registrar un ajuste manual que solicite motivo (dropdown: conteo físico, merma) y nuevo valor de stock, conectado a `POST /api/inventario/ajustes`.
  - [ ] Implementar en `InventarioPage.tsx` la visualización de equivalencias de stock por producto (obtenidas de `GET /api/productos/{id}/equivalencias`), mostrando la cantidad equivalente en cada unidad de medida configurada (Req 8 CA2).
  - [ ] Implementar en `InventarioPage.tsx` la indicación visual de productos inactivos en el listado (Req 8 CA3).

- [ ] **T-18 Página de Importación (ImportarCatalogoPage)** (Cubre Req 7)
  - [ ] Crear `src/frontend/src/pages/ImportarCatalogoPage.tsx` con formulario de subida de archivo XLSX y selector de regla de actualización (actualizar o rechazar), conectado a `POST /api/importacion/catalogo`.
  - [ ] Implementar en `ImportarCatalogoPage.tsx` la sección de carga masiva de precios con subida de archivo, conectado a `POST /api/importacion/precios`.
  - [ ] Implementar la visualización del resultado de importación mostrando `total_filas`, `productos_cargados`, `productos_actualizados` y la lista de errores por fila.

## Fase / Sprint 9: Integración, Pruebas y Verificación Final

- [ ] **T-19 Integración Backend-Frontend y Registro de Rutas** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8)
  - [ ] Registrar los routers `CategoriaRouter`, `ProductoRouter`, `InventarioRouter` e `ImportacionRouter` en `main.py` bajo el prefijo `/api`.
  - [ ] Configurar en `App.tsx` las rutas de React Router hacia `ProductosPage`, `CategoriasPage`, `InventarioPage` e `ImportarCatalogoPage`.
  - [ ] Verificar que el `api/client.ts` apunte correctamente a la base URL del backend y que todos los componentes consuman los endpoints correctos.
  - [ ] Ejecutar la creación de tablas en la base de datos al iniciar la aplicación (crear tablas desde `models.py` en el startup de FastAPI).

- [ ] **T-20 Pruebas de Validación de Reglas de Negocio** (Cubre Req 1, Req 2, Req 3, Req 4, Req 5, Req 6, Req 7, Req 8)
  - [ ] Verificar que el registro de producto con campos obligatorios faltantes o sin categoría sea rechazado con mensaje de error claro (Req 1 CA2).
  - [ ] Verificar que no se permitan productos duplicados por código en el catálogo (Req 1 CA5).
  - [ ] Verificar que la eliminación de una categoría con productos asignados sea bloqueada (Req 2 CA2).
  - [ ] Verificar que la configuración de una unidad alternativa sin factor de conversión sea rechazada (Req 3 CA4).
  - [ ] Verificar que un precio de venta menor o igual a cero sea rechazado (Req 4 CA2).
  - [ ] Verificar que un ajuste manual con stock negativo sea rechazado (Req 6 CA3).
  - [ ] Verificar que la importación reporte errores por fila sin cargar registros inválidos (Req 7 CA2).
  - [ ] Verificar que la consulta de stock muestre equivalencias en todas las unidades configuradas y refleje estado de inactividad y bajo stock (Req 8 CA2, CA3, CA4).
