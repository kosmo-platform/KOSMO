# Instalar KOSMO

Este paquete descarga imágenes preparadas y levanta KOSMO localmente. No requiere
Git, Python, Node ni Bun en tu equipo. Necesitas conexión a Internet para
la primera descarga y para utilizar los proveedores de IA.

## 1. Preparar Docker

| Equipo | Instalar | Arquitectura de las imágenes |
| --- | --- | --- |
| Windows 10/11 compatible con Docker Desktop | Docker Desktop, WSL 2 y contenedores Linux | `linux/amd64` o `linux/arm64`, según el procesador |
| macOS Intel | Docker Desktop para Intel | `linux/amd64` |
| macOS Apple Silicon | Docker Desktop para Apple Silicon | `linux/arm64` |
| Linux (Ubuntu, Debian, Fedora, etc.) | Docker Engine y plugin Docker Compose | `linux/amd64` o `linux/arm64` |
| Kali Linux | Docker Engine para Debian y plugin Compose; seguir la indicación de Docker para distribuciones derivadas | `linux/amd64` o `linux/arm64` |

Docker selecciona la arquitectura automáticamente. No añadir `platform: linux/amd64`
para los Mac ARM. No se distribuyen imágenes de 32 bits. La compatibilidad requiere
que Docker y los contenedores Linux funcionen en ese sistema; no depende de la marca
de la laptop. Windows debe tener habilitada la virtualización. Si Linux/Kali corre
dentro de otra VM, revisar también los recursos y permisos de esa VM.

Como presupuesto inicial, recomendamos 16 GB de RAM en la laptop, al menos 6 GB
asignados a Docker, 2 CPU disponibles y 15 GB libres. Son recomendaciones para
pruebas, no una garantía para cualquier proyecto generado. El runner tiene un
límite inicial de 2.5 GB y admite hasta 2 generaciones simultáneas por defecto. Puedes ajustar sus
recursos en `.env.docker` y volver a ejecutar el inicio.

Instalación oficial:

- [Docker Desktop en Windows](https://docs.docker.com/desktop/setup/install/windows-install/)
- [Docker Desktop en Mac](https://docs.docker.com/desktop/setup/install/mac-install/)
- [Docker Engine en Linux](https://docs.docker.com/engine/install/)
- [Debian y derivados como Kali](https://docs.docker.com/engine/install/debian/)
- [Plugin Compose en Linux](https://docs.docker.com/compose/install/linux/)

Abre Docker Desktop y espera a que esté listo. En Linux, el usuario que ejecuta el
instalador debe poder usar `docker info`; configura los permisos según la guía
oficial. Si usas Docker con restricciones que impiden contenedores privilegiados,
este paquete no podrá iniciar el daemon dedicado de generación.

Comprueba:

```text
docker version
docker compose version
docker info
```

Usa Compose v2.24 o posterior. No uses el antiguo comando `docker-compose`.

## 2. Descargar y extraer

Descarga el ZIP de una versión publicada y extráelo en una carpeta propia, por
ejemplo `Documentos/kosmo`. No ejecutes los scripts dentro del ZIP. Mantén juntos
`compose.yaml`, `VERSION`, `.env.example`, `configure.py` y `postgres/`.

El ZIP incluye una versión inicial y sigue el canal `latest`. En cada inicio,
comprueba la última entrega publicada por el CD y elige el mismo commit para
frontend, backend y runner. El responsable debe haber hecho públicas las tres
imágenes. Si aparece `denied` o `manifest unknown`, consulta al responsable.

## 3. Iniciar

En Windows, abre PowerShell dentro de la carpeta extraída:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\kosmo.ps1 -Action start
```

La opción `Bypass` se aplica solo a ese proceso para ejecutar el script descargado.
Revisa el contenido del script antes de ejecutarlo si tu organización lo exige.

En Linux, Kali o macOS, abre una terminal en la carpeta extraída:

```bash
bash kosmo.sh start
```

El primer inicio:

1. Genera `.env.docker` con un nombre de proyecto Docker único, contraseña de BD, secreto JWT y clave de cifrado nuevos.
2. Descarga las imágenes correspondientes a tu CPU.
3. Inicializa PostgreSQL y aplica las migraciones incluidas en el backend.
4. Prepara el runner en un daemon Docker dedicado y comprueba su arranque.
5. Espera a que el backend y el frontend estén saludables.

No copies ni renombres `.env.example` como `.env.docker`: contiene marcadores que
el instalador sustituye automáticamente. Si `.env.docker` ya existe, se conserva y
se valida antes de descargar imágenes. Un archivo copiado con `__VERSION__` u otros
marcadores pendientes produce un mensaje de configuración incompleta.

La primera descarga puede tardar varios minutos. El script conserva la configuración
en los siguientes inicios y nunca regenera los secretos de una instalación existente.
En los siguientes inicios consulta `latest`. Si hay otra entrega, descarga las
imágenes, respalda la instalación y actualiza los contenedores conservando datos y
claves. Si no cambió la entrega, reutiliza las imágenes y no crea otro respaldo ni
reinicia los servicios saludables. El runner también se actualiza en el daemon
dedicado. No ejecutes el inicio durante una generación; si detecta un runner activo,
la actualización se detiene y puedes repetirla al terminar.

Cada instalación nueva recibe su propio nombre de proyecto Docker y sus propios
volúmenes. Así, extraer el paquete en otra carpeta no reutiliza por accidente la
base de datos de una prueba anterior con una contraseña diferente. Para actualizar
una instalación existente, conserva su `.env.docker` y utiliza la acción `update`.
No cambies `KOSMO_PROJECT` para actualizar: identifica los volúmenes de esa instalación.

Abre **http://localhost:3000**, registra tu cuenta y accede. Cada instalación tiene
usuarios, proyectos y datos propios. No incluye cuentas ni proyectos de otras personas.
Si el puerto está ocupado, cambia `KOSMO_PORT=3000` en `.env.docker` por otro puerto
libre, por ejemplo `3100`, y vuelve a iniciar. Usa entonces `http://localhost:3100`.

## 4. Probar la aplicación

1. Registra una cuenta e inicia sesión.
2. Crea un proyecto y vuelve a abrirlo.
3. En Ajustes → API Keys, configura tu clave de un proveedor de IA.
4. Selecciona proveedor/modelo para los agentes de las fases y para el agente de código.
5. Completa las fases de proyecto (**Brief → Roadmap → Specs**) y avanza en cada spec (**Visión → Requisitos → Código**); diseño y tareas técnicas se sintetizan automáticamente antes de generar código.
6. Ejecuta la generación de código. Por defecto (`CODEGEN_RETENTION=delete` y `CODEGEN_SYNC_GITHUB=true`), tras los intentos de autocorrección KOSMO sube el código a GitHub (mostrando advertencias si quedara alguna observación) y limpia el workspace temporal; el código se conserva en el volumen `workspaces` si usas `CODEGEN_RETENTION=keep`, `CODEGEN_SYNC_GITHUB=false` o si el push a GitHub falla (`push_failed`) para que puedas publicarlo después.

Las llamadas de IA usan la cuota de tu proveedor. El paquete no incluye claves de IA.
La configuración inicial sincroniza el código con GitHub (`CODEGEN_SYNC_GITHUB=true`)
para poder desplegarlo en Render. Antes de generar, abre Ajustes → Integraciones →
Conectar con GitHub. Copia el código que muestra KOSMO, pulsa **Abrir GitHub para
autorizar**, introduce el código y autoriza la aplicación KOSMO. La conexión se
confirmará automáticamente. Después selecciona o crea un repositorio en los ajustes
del proyecto. Si ya generaste código con `CODEGEN_SYNC_GITHUB=false`, utiliza
**Publicar código en GitHub** en la fase Código: verifica y sube los archivos existentes
sin ejecutar de nuevo el agente de IA. El modo local sigue disponible con `false`.
Usa `CODEGEN_RETENTION=delete` si GitHub es la fuente de verdad y no quieres almacenar código en el servidor.

El paquete ya incluye el Client ID público de la OAuth App de KOSMO. No tienes que
crear una OAuth App, proporcionar un Client Secret ni configurar callbacks. Cada
usuario autoriza su propia cuenta; KOSMO almacena su token cifrado en su instalación.
Si el código expira o cancelas la autorización, inicia una nueva conexión.

La interfaz usa `KOSMO_PORT=3000` y la API `KOSMO_API_PORT=8000`. Ambos puertos se
publican solo en `127.0.0.1`. Puedes cambiarlos sin modificar la OAuth App de GitHub.
La autorización Device Flow funciona igual en Docker y en instalaciones por consola.

## Cambiar una instalación existente al nuevo registro

1. Descarga y extrae el ZIP publicado por la cuenta de destino en una carpeta
   aparte. En la instalación anterior, espera a que termine cualquier generación
   y ejecuta `backup` mientras esté en marcha.
2. Copia tu `.env.docker` actual a la carpeta del ZIP nuevo. Conserva
   `KOSMO_PROJECT`, los puertos y los valores originales de `POSTGRES_PASSWORD`,
   `JWT_SECRET_KEY` y `ENCRYPTION_KEY`.
3. Si cambió el registro, copia `KOSMO_REGISTRY` de la nueva `.env.example` y
   asigna a `KOSMO_VERSION` el valor literal que contiene el archivo `VERSION`
   del ZIP nuevo. Así la instalación comienza con una versión publicada en
   el nuevo registro, incluso si antes estaba fijada a una versión del anterior.
   Usa también el `GITHUB_CLIENT_ID` del ZIP nuevo. Si conservas variables de
   OAuth con callback o de Supabase de una instalación antigua, puedes retirarlas.
4. Ejecuta `stop` desde la carpeta anterior y `start` desde la nueva, en el
   mismo Docker. Comprueba que aparecen tus proyectos y que la conexión con GitHub
   funciona. Si la OAuth App fue reemplazada, vuelve a conectar GitHub en
   **Ajustes → Integraciones**.

## Operaciones habituales

| Acción | Windows, después de `powershell -NoProfile -ExecutionPolicy Bypass -File` | Linux/macOS/Kali |
| --- | --- | --- |
| Iniciar | `.\kosmo.ps1 -Action start` | `bash kosmo.sh start` |
| Ver estado | `.\kosmo.ps1 -Action status` | `bash kosmo.sh status` |
| Ver logs | `.\kosmo.ps1 -Action logs` | `bash kosmo.sh logs` |
| Detener conservando datos | `.\kosmo.ps1 -Action stop` | `bash kosmo.sh stop` |
| Respaldar | `.\kosmo.ps1 -Action backup` | `bash kosmo.sh backup` |
| Actualizar a una versión publicada | `.\kosmo.ps1 -Action update -Version v1.0.1` | `bash kosmo.sh update v1.0.1` |
| Volver a seguir la última entrega | `.\kosmo.ps1 -Action update` | `bash kosmo.sh update` |

Espera a que terminen las generaciones antes de detener, respaldar o actualizar.
La actualización realiza un respaldo, verifica las nuevas imágenes y recrea los
contenedores conservando los volúmenes. Las migraciones nuevas pueden cambiar el
esquema: volver a una imagen anterior no garantiza revertir la base de datos.

No necesitas descargar otro ZIP ni escribir hashes para las próximas entregas:
ejecuta `start` cada vez que quieras abrir la aplicación y buscar actualizaciones.
La actualización ocurre al ejecutar el script; no permanece comprobando en segundo
plano. Si GHCR no está disponible, el script informa el fallo y conserva los
contenedores actuales. Antes de la primera publicación de `latest`, utiliza la
versión inicial del ZIP, también comprobada en GHCR.

Para mantener una versión concreta, configura `KOSMO_UPDATE_CHANNEL=pinned` en
`.env.docker`, o utiliza `update -Version v1.0.1`. `update` sin versión vuelve al
canal `latest`. `KOSMO_VERSION` muestra el commit realmente instalado; que muestre
un hash es normal aunque estés siguiendo automáticamente `latest`.

El respaldo contiene `database.dump`, `workspaces.tar.gz` y una copia de `.env.docker`.
Consérvalo en un lugar privado. Para una recuperación, deben restaurarse los datos y
la configuración original juntos; solicita ayuda al responsable antes de reemplazar
una instalación existente. **No compartas tus respaldos como instalador.**

No borres ni reemplaces `ENCRYPTION_KEY`: las API keys guardadas dependen de ella.
No uses `docker compose down -v` para detener normalmente: elimina los volúmenes.
No compartas `.env.docker`, `.env.docker.previous` ni el directorio `backups`.

## Probar el despliegue en Render

1. En Render, vincula GitHub y crea una clave del workspace con permisos para trabajar con Blueprints y consultar los servicios y despliegues. Conserva la clave en **Ajustes → Integraciones → Render** de KOSMO.
2. Publica el código de una especificación en la rama vinculada de GitHub. En **Código**, pulsa **Desplegar en Render**.
3. KOSMO prepara y aprueba el Blueprint y muestra los enlaces de la web y la API cuando ambas estén en vivo con el mismo commit. Los siguientes pushes a la rama vinculada disparan otro despliegue en Render.

La creación automática de Blueprints está en [acceso anticipado de Render](https://render.com/changelog/create-blueprints-using-the-render-cli-or-mcp-server). El asistente web de Render sigue disponible desde **Código**.

## Diagnóstico

- **Docker no responde:** abre Docker Desktop o inicia Docker Engine y revisa permisos.
- **`denied` / `manifest unknown`:** comprobar que la versión existe y las imágenes son públicas.
- **Puerto ocupado:** cambia `KOSMO_PORT` y vuelve a iniciar.
- **Error de recursos del runner:** aumenta la memoria de Docker o ajusta el límite del runner.
- **`CODEGEN_HOST_WORKSPACE_ROOT must be configured...`:** el backend quedó con una configuración anterior o se inició fuera del Compose del instalador. Ejecuta de nuevo `start` (Windows: `kosmo.ps1 -Action start`; Linux/macOS: `bash kosmo.sh start`) y, si persiste, recrea el backend una sola vez con `docker compose --env-file .env.docker -f compose.yaml up -d --force-recreate backend`. No es un error del modelo ni de Windows; es la traducción de la ruta del workspace para Docker-out-of-Docker.
- **Tiempo de espera agotado:** usa la acción `logs` y `status`; revisa descarga, migraciones y daemon.
- **Generación sin proveedor:** configura tu clave y los agentes dentro de la aplicación.
- **`password authentication failed for user "postgres"`:** la contraseña de `.env.docker` no coincide con la que conserva el volumen de PostgreSQL. Esto puede ocurrir si se regeneró el archivo o se reutilizó el mismo `KOSMO_PROJECT` en otra carpeta. Recupera la configuración original o solicita ayuda para sincronizar la contraseña conservando los datos. Reiniciar PostgreSQL no cambia la contraseña almacenada.
- **Fallo del daemon en Linux rootless / entornos restringidos:** usar un Engine que permita el daemon dedicado privilegiado.

Tanto el frontend (`127.0.0.1:3000`) como la API backend (`127.0.0.1:8000`) se publican únicamente en la interfaz local de tu equipo (`127.0.0.1`). PostgreSQL y el daemon Docker de generación no exponen puertos hacia el host. El daemon
de generación es un contenedor privilegiado independiente; no utiliza el socket del
Docker del equipo. Esta arquitectura está destinada a una instalación local de
evaluación, no a alojar un servicio abierto a Internet sin una configuración adicional.
