# Catálogo Dinámico de Modelos y Proveedores (`app/core/catalog/`)

Este paquete implementa el **Patrón Adapter / Strategy** para mantener los modelos de IA de KOSMO actualizados dinámicamente sin acoplamiento estático ni dependencia de precios manuales.

## Arquitectura y Componentes

1. **`base_adapter.py` (`BaseModelAdapter`)**:
   Interfaz abstracta que define el contrato común para todos los proveedores:
   - `build_request(api_key)`: Genera la configuración agnóstica (`RequestConfig`: URL, cabeceras y parámetros).
   - `parse_models(payload)`: Filtra y normaliza la respuesta JSON del proveedor retornando instancias de `DiscoveredModel`.

2. **`adapters/`**:
   Implementaciones concretas por proveedor:
   - `openai.py`: Consulta `https://api.openai.com/v1/models` y filtra familias `gpt-4`, `gpt-5`, `o1`, `o3` y `chatgpt-`, descartando embeddings y audio.
   - `google.py`: Consulta `v1beta/models`, valida `generateContent` y limpia el prefijo `models/`.
   - `anthropic.py`: Consulta `v1/models` filtrando modelos conversacionales `claude-`.
   - `deepseek.py`: Consulta `/models` filtrando identificadores `deepseek-`.

3. **`registry.py`**:
   Registro central que asocia cada identificador de proveedor (`openai`, `google`, `anthropic`, `deepseek`) con su adaptador correspondiente mediante `get_model_adapter()`.

4. **`models.py` (`ProviderModel`)**:
   Modelo SQLAlchemy que persiste en PostgreSQL los modelos descubiertos en la tabla `provider_models` con unicidad `(provider, model_id)`.

5. **`service.py` (`ProviderCatalogService`)**:
   Servicio unificado que actúa como **Sola Fuente de Verdad (Single Source of Truth)**:
   - Carga `default_catalog.json` como respaldo para arranques en frío (Cold Start).
   - Fusiona modelos descubiertos en PostgreSQL con la lista base.
   - Sincroniza modelos obtenidos de las respuestas HTTP de validación de claves en `sync_provider_models()`.
   - Provee resolución resiliente (`resolve_model`) para evitar fallos de ejecución ante modelos deprecados.
