# Catálogo Dinámico de Modelos y Proveedores (`app/core/catalog/`)

Este paquete implementa el **Patrón Adapter / Strategy** para mantener los modelos de IA de KOSMO actualizados dinámicamente mediante consultas a las APIs oficiales de cada proveedor, **sin modelos quemados (zero burned-in) ni mocks**.

## Arquitectura y Componentes

1. **`base_adapter.py` (`BaseModelAdapter`)**:
   Interfaz abstracta que define el contrato común para todos los proveedores:
   - `build_request(api_key)`: Genera la configuración agnóstica (`RequestConfig`: URL, cabeceras y parámetros).
   - `parse_models(payload)`: Filtra y normaliza la respuesta JSON real del proveedor retornando instancias de `DiscoveredModel`.

2. **`adapters/`**:
   Implementaciones concretas que consumen los endpoints oficiales:
   - `openai.py`: Consulta `https://api.openai.com/v1/models` y filtra familias de inferencia activa (`gpt-4*`, `gpt-5*`, `o1*`, `o3*`, `chatgpt-*`), descartando embeddings, audio (`transcribe`, `diarize`), imagen (`image`), búsquedas en vista previa (`preview-search`) y snapshots cerrados (`0314`).
   - `google.py`: Consulta `v1beta/models`, valida el método `generateContent`, limpia el prefijo `models/` y excluye modelos discontinuados (`gemini-1.0*`, `imagen-*`) y snapshots fijos (`*-001`).
   - `anthropic.py`: Consulta `v1/models` de Anthropic y extrae los modelos conversacionales `claude-*`.
   - `deepseek.py`: Consulta `/models` de DeepSeek y extrae los modelos oficiales (`deepseek-chat`, `deepseek-reasoner`).

3. **`registry.py`**:
   Registro central que asocia cada identificador de proveedor (`openai`, `google`, `anthropic`, `deepseek`) con su adaptador correspondiente mediante `get_model_adapter()`.

4. **`models.py` (`ProviderModel`)**:
   Modelo SQLAlchemy que persiste en PostgreSQL los modelos descubiertos en la tabla `provider_models` con unicidad `(provider, model_id)`.

5. **`service.py` (`ProviderCatalogService`)**:
   Servicio unificado que actúa como **Sola Fuente de Verdad (Single Source of Truth)**:
   - `default_catalog.json`: Contiene únicamente la estructura de proveedores con `models: []`. No contiene ningún modelo quemado ni simulado.
   - Carga y sirve exclusivamente los modelos persistidos en PostgreSQL (`provider_models`) descubiertos de llamadas reales.
   - Sincroniza modelos obtenidos de las respuestas HTTP de validación de claves en `sync_provider_models()`.
   - Provee resolución resiliente (`resolve_model`) para evitar fallos de ejecución ante modelos deprecados o selecciones personalizadas.

## Invariante de Seguridad y Gating de API Keys

- **Cero Modelos Quemados**: Si un proveedor no ha sido sincronizado con una clave válida, su lista de modelos es estrictamente `[]`.
- **Autenticación Externa Obligatoria**: Las APIs de OpenAI, Google, Anthropic y DeepSeek exigen tokens válidos (retornan `HTTP 401 Unauthorized` ante peticiones sin autenticación). El backend nunca realiza consultas a proveedores si la API key no está registrada en el sistema.
- **Sincronización Transparente**: El descubrimiento de modelos en vivo ocurre durante la validación de la clave (`_test_provider_key`), al consultar claves existentes si la BD está limpia, o a través del endpoint autenticado `POST /api/v1/api-keys/{provider}/sync-models`.
