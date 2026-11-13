# Idioma de generación por proyecto

Esta entrega permite elegir español o inglés para las operaciones documentales de cada proyecto. La interfaz conserva su selector global independiente.

## Configuración

- Al crear un proyecto se propone el idioma de la interfaz, pero el usuario puede elegir otro.
- En Configuración del proyecto, General, seleccionar otro idioma abre la confirmación de traducción del contenido existente. El idioma se guarda al terminar correctamente.
- El backend guarda `projects.content_language` y lo devuelve en las respuestas de proyectos. El cliente no envía un idioma distinto por cada llamada de generación.
- Los proyectos anteriores reciben español como preferencia inicial para conservar el comportamiento anterior. Esto no traduce ni modifica los documentos existentes.

El selector del proyecto solicita primero confirmación. Cancelar conserva el idioma anterior sin escribir cambios. Aceptar traduce los documentos existentes y guarda el nuevo idioma para las próximas operaciones. Un proyecto vacío usa el mismo flujo de confirmación, sin necesitar llamadas al traductor.

## Traducción de documentos existentes

1. Configurar **Agente traductor** en Configuración global, Coding Agents, o sobrescribirlo en la configuración de agentes del proyecto. Requiere un proveedor, un modelo y una API key. Admite los proveedores de la fábrica compartida: OpenAI, Anthropic, Google y DeepSeek. No se asigna automáticamente al guardar una clave.
2. Entrar en un proyecto con contenido generado y cambiar la bandera de la interfaz. La interfaz cambia inmediatamente. Si el contenido está en otro idioma, aparece el aviso para traducirlo.
3. Aceptar para iniciar el modal con el inventario y el progreso por documento. Rechazar conserva el idioma de los documentos.
4. El aviso no se repite al cambiar de fase dentro del mismo proyecto. Cambiar explícitamente de idioma o salir y volver al proyecto permite una nueva comprobación. Fuera del workspace no aparece automáticamente.
5. En Configuración del proyecto, General, seleccionar **Español** o **Inglés** inicia el flujo para ese idioma, aunque sea distinto al de la interfaz. No hay un botón adicional de traducción. La lista de confirmación muestra las fases y permite desplazarse por todos los documentos incluidos.

El inventario incluye los documentos generados de Discovery, Roadmap, Overview, Requirements y las normas documentales (Steering), además de las descripciones de Specs. No traduce código, Design, Tasks, historial de chat ni resultados históricos de calidad. El nombre del proyecto y los nombres originales de las especificaciones se conservan porque también identifican dependencias y rutas usadas por la generación de código. Las traducciones visibles de las especificaciones se guardan aparte en `specs.localized_names`, por idioma. La API conserva `name` y añade `display_name`, resuelto según el idioma del proyecto, con respaldo en el nombre original. Las tarjetas, dependencias, navegación y encabezados utilizan el nombre visible sin enviarlo como identidad técnica.

Si los documentos ya están en el idioma seleccionado pero faltan nombres visibles, el aviso solicita traducir solo esos nombres. Las traducciones existentes se reutilizan al volver a un idioma. Los nombres se guardan en la misma transacción que los documentos. Un fallo conserva todo el estado anterior. Al generar especificaciones se registra su nombre en el idioma de origen. Un cambio real del nombre original invalida sus traducciones anteriores.

La comparación usa la preferencia del proyecto y una comprobación local del contenido en español e inglés. Esta última reconoce rótulos y palabras frecuentes, y permite detectar documentos anteriores aunque se haya cambiado antes la preferencia de generación. Es una heurística conservadora, no un clasificador universal ni una llamada adicional al LLM.

El traductor usa LangGraph con tres pasos: proteger elementos técnicos, traducir y validar. No realiza refinamiento ni analiza el contexto de otras fases. Protege código incrustado, enlaces, identificadores, nombres, números y sintaxis Markdown. Comprueba la estructura y rechaza respuestas que alteren elementos protegidos. Estas comprobaciones no demuestran por sí solas equivalencia semántica de toda la prosa.

La comparación estructural normaliza únicamente los saltos de línea suaves que dividen el texto dentro del mismo párrafo. Conserva las diferencias entre párrafos, títulos, listas, tablas, formato y saltos explícitos, además de comprobar los literales de código y los destinos de enlaces.

Los fallos de traducción muestran el documento afectado, el modelo y una referencia de diagnóstico. Se distinguen alteraciones de estructura o contenido protegido, respuestas vacías o truncadas, tiempos de espera, cuotas, autorización y disponibilidad del proveedor. Solo un código estructurado del proveedor permite informar un exceso de contexto. Los errores de validación ofrecen reintentar o abrir la configuración del traductor, sin atribuir automáticamente el fallo a la capacidad del modelo ni cambiarlo sin consentimiento. Los logs relacionan la referencia con el motivo de finalización, consumo disponible y cantidades de elementos estructurales. No contienen el texto del documento, respuestas completas ni claves API.

Se ejecutan hasta tres documentos en paralelo. No se rechaza un documento por tener un párrafo, una tabla o una línea HTML extensa. El texto protegido se divide automáticamente en fragmentos contiguos, conservando los separadores originales y sin cortar marcadores. Se recompone el documento completo antes de validarlo. Si el proveedor trunca una respuesta, se descarta esa salida y se reintenta el texto original en fragmentos más pequeños. Se mantienen los timeouts de cada petición al proveedor, sin un límite global de diez minutos para todo el proyecto.

Cada fragmento también se comprueba antes de recomponer el documento. Si el modelo pierde, duplica, inventa o reordena marcadores protegidos, se descarta esa respuesta y se reintenta el texto original con fragmentos más pequeños, hasta dos niveles de subdivisión y un último reintento por fragmento. Si el problema persiste, se rechaza la traducción. El log registra únicamente cantidades de marcadores ausentes o adicionales y si cambió el orden, sin incluir el texto de los documentos.

Solo al terminar correctamente se guardan todos los resultados y el nuevo idioma en una transacción. Si el contenido original cambió mientras se traducía, se rechaza el guardado y se solicita reintentar con la versión actual. Los intentos fallidos pueden haber consumido tokens, que se registran igualmente.

Un bloqueo de PostgreSQL impide dos traducciones simultáneas del proyecto y rechaza nuevas mutaciones mientras se traduce. La interfaz comprueba cambios sin guardar en el editor. Las propuestas de chat y revisiones de calidad anteriores se conservan como historial, pero se invalidan para evitar reaplicarlas sobre documentos traducidos. El editor y la caché se actualizan tras confirmar el guardado.

El flujo está vinculado a la conexión SSE. Cerrar o recargar la página durante la ejecución puede cancelar el trabajo. Si la conexión se pierde justo al guardar, hay que comprobar el idioma actual antes de repetir. No existe todavía un trabajo persistente que continúe y se reconecte tras cerrar el navegador.

## Operaciones incluidas

Discovery, Roadmap, Specs, Overview y Requirements reciben el idioma del proyecto. La misma regla se aplica al creador, continuaciones de respuestas, revisor, chat de fase, propuestas de propagación y mecanismos de calidad de esas fases.

La configuración se toma del proyecto en el servidor. La política documental se aplica por operación sobre el modelo ya elegido, sin modificar la instancia de proveedor compartida. Se conservan esquemas JSON, valores de estado, identificadores y referencias de dependencias.

Los nombres originales existentes de productos y especificaciones se mantienen dentro de los documentos al cambiar de idioma. Sus etiquetas visibles se resuelven por separado. Los rótulos de las plantillas pueden traducirse, pero no deben reemplazarse palabras dentro de esos nombres. Los lectores de propuestas de Specs y la recuperación de requisitos incompletos aceptan los rótulos en español e inglés.

Codegen y los flujos heredados de Design y Tasks quedan fuera de la política nueva. No se cambia su implementación, navegación ni plantillas.

## Migración

La revisión Alembic `e47d4983df49`, generada desde el modelo SQLAlchemy, añade el idioma y su restricción a `es`/`en`. La revisión `f7fde7313475` habilita el registro de consumo con la categoría `translation`.

Desde el directorio backend, en el entorno de desarrollo configurado:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

El arranque mediante Docker utiliza el flujo existente de migraciones de su entrypoint. Ambas revisiones están aplicadas en el stack Docker local de desarrollo. No se eliminan los volúmenes existentes.

## Verificación

Las pruebas específicas están en `test_project_document_language.py` y `test_project_language_persistence.py`. Las de persistencia se habilitan con `KOSMO_TEST_DATABASE_URL` apuntando explícitamente a una base de pruebas migrada. No usar una base de producción.

En frontend, `project-language.test.tsx` comprueba la independencia entre idioma de interfaz y selección del proyecto, además de las propuestas de Specs en ambos idiomas. El renderizado con i18next se aísla en un proceso de prueba porque otras pruebas existentes sustituyen globalmente ese módulo.

Las pruebas de proveedores usan dobles y no llaman a APIs reales. La prueba de traducción real debe hacerse con el proveedor configurado por el usuario. `test_project_translation.py` verifica protección documental, concurrencia, guardado atómico, autorización, SSE, conflictos e invalidación de propuestas. `project-translation.test.ts` comprueba las visitas, cambios de idioma y eventos de progreso.

### Resultado de la revisión del 3 de noviembre de 2026

- Backend completo tras incorporar traducción: 163 pruebas aprobadas, una omitida y tres fallos ya presentes en el commit base `9f35ff5`. Se reprodujeron esos tres fallos sobre una copia sin modificar de la rama. Una prueba adicional posterior comprueba nombres técnicos en español dentro de documentos ingleses.
- Los fallos previos son dos casos de `test_agent_initialization.py` y `test_fetch_requirements_downstream` en `test_cascade_propagation.py`. Este último todavía espera la antigua relación Requirements hacia Design. No se modificó ese comportamiento ni la prueba porque pertenece a la refactorización del compañero.
- Frontend: 40 pruebas aprobadas, compilación y TypeScript correctos. Lint sin errores, con 23 advertencias existentes.
- Migración verificada en PostgreSQL aislado: subida, reversión, valor inicial para filas anteriores, rechazo de idioma inválido y coincidencia del esquema con los modelos.

La revisión Alembic `ad91eed00af6` añade únicamente `specs.localized_names` como JSONB con valor inicial vacío. No renombra especificaciones ni modifica IDs, dependencias o carpetas existentes.
