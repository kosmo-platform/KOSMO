# Entrega continua e instalación distribuible

## Plan implementado

1. Frontend de producción: servidor Bun que sirve SSR de TanStack Start, assets y proxy
   de API/SSE en el mismo origen. Una única URL local; sin Vite/HMR en la instalación.
2. Compose distribuible: imágenes publicadas, PostgreSQL oficial, datos en volúmenes,
   comprobaciones de salud y daemon dedicado para generación de código.
3. Instalador: scripts Windows/Unix; generan secretos una sola vez y permiten iniciar,
   detener, consultar, respaldar y actualizar por versión.
4. Pipeline: lint/pruebas, seis builds en paralelo (frontend, backend y runner, cada
   uno en AMD64 y ARM64 nativos), pruebas de instalación
   por arquitectura, manifiestos multiplataforma y paquete ZIP con checksum.
5. Manual de instalación: `install/README.md`.

## Transferir a otra cuenta de GitHub

1. Desde el repositorio de origen, usa **Settings → General → Danger Zone →
   Transfer ownership**. Usa una cuenta de destino sin un repositorio llamado
   `KOSMO`. Completa la aceptación desde el destino si GitHub la solicita. La
   transferencia conserva commits, ramas, tags, pull requests e issues. Conserva
   la visibilidad del repositorio y revisa los permisos del equipo en el destino.
2. [Transfiere la OAuth App existente](GITHUB_DEVICE_FLOW.md#transferir-la-app-existente).
   La nueva cuenta acepta la app por separado. Confirma el ID público allí.
3. En el repositorio transferido, abre **Settings → Secrets and variables →
   Actions → Variables**. Crea o verifica `KOSMO_GITHUB_CLIENT_ID` con ese ID.
4. Sube el cambio del instalador y ejecuta el workflow desde `main` del repositorio
   transferido. Los paquetes de GHCR pertenecen a su cuenta de origen. Actions
   generará los tres paquetes bajo la cuenta de destino con el procedimiento de
   activación que sigue. Conserva el registro anterior para quienes todavía usan
   el ZIP anterior.
5. Tras publicar, compara las ramas y tags del destino con los del origen previo
   a la transferencia. En los clones que deban seguir usando este repositorio,
   configura el remoto con `git remote set-url origin https://github.com/PROPIETARIO/KOSMO.git`.

[Transferencia de repositorios](https://docs.github.com/en/repositories/creating-and-managing-repositories/transferring-a-repository) · [Permisos de paquetes y transferencias](https://docs.github.com/en/packages/learn-github-packages/about-permissions-for-github-packages#about-repository-transfers)

## Activación en GitHub (una vez)

1. Subir estos archivos al repositorio. El workflow está en `.github/workflows/cd.yml`.
2. Habilitar GitHub Actions si está desactivado. Las políticas del repositorio/organización
   deben permitir `packages: write` y los runners `ubuntu-24.04`/`ubuntu-24.04-arm`.
3. Configurar `KOSMO_GITHUB_CLIENT_ID` como variable de Actions. El workflow publica
   las imágenes con `GITHUB_TOKEN`.
4. Esperar que el primer workflow haya creado las imágenes. En Packages, abrir `kosmo-frontend`,
   `kosmo-backend` y `kosmo-codegen-runner` y cambiar su visibilidad a **Public**.
   La visibilidad del repositorio no convierte automáticamente las imágenes en públicas.
   Si `publish` falla en la comprobación de descarga pública, cambiar las tres
   visibilidades y usar **Re-run failed jobs**. Los paquetes ya estarán creados;
   el ZIP se genera después de que esta comprobación pase.
5. Esperar a que termine el workflow de `main`. No hace falta crear tags manuales:
   cada push genera el hash de la entrega y promueve `latest` cuando pasa las pruebas.
6. Descargar el artefacto `kosmo-installer-sha-COMMIT` de Actions. Dentro están el ZIP
   distribuible y su checksum. El ZIP de artefactos de GitHub puede envolver estos
   dos archivos: compartir el ZIP `kosmo-sha-COMMIT.zip` contenido, no confundir ambos.

Los pushes a `main` producen `sha-COMMIT`, `latest` y `edge`. Los tags `vX.Y.Z`
producen además su versión estable. Los PR solo verifican. El ZIP sigue `latest`:
cada ejecución de `start` consulta el canal, respalda y actualiza si cambió el commit.
El instalador conserva claves y volúmenes. No hay comprobaciones en segundo plano.
Los usuarios pueden seleccionar `KOSMO_UPDATE_CHANNEL=pinned` para fijar una versión.

El CD publica primero las tres imágenes inmutables y verifica su descarga pública.
Después promueve los canales, publicando backend al final como indicador de entrega.
El índice OCI lleva `org.opencontainers.image.revision`; `install/release.py` consulta
ese indicador sin credenciales de GitHub, verifica las tres imágenes del commit y
selecciona el mismo `sha-COMMIT` para todas. No mezcla etiquetas móviles de entregas
distintas ni mantiene un runner antiguo bajo una etiqueta reutilizada. Un fallo de
build, smoke o descarga pública impide promover una nueva entrega.

## Repositorio privado e imágenes públicas

El repositorio puede ser privado y los tres paquetes de GHCR públicos. GitHub
separa la visibilidad del paquete de los permisos heredados del repositorio.
Configurar **Public** una sola vez para cada paquete; los nuevos tags del CD
pertenecen a esos mismos paquetes y conservan esa visibilidad. No eliminar los
paquetes ni cambiar sus nombres en cada publicación.

El cambio inicial a Public se realiza en **Package settings > Change visibility**.
La API REST documentada de Packages no ofrece una operación para cambiar esa
visibilidad. El workflow usa `GITHUB_TOKEN` para publicar y comprueba por separado,
sin credenciales de GitHub/Docker, que la versión se puede descargar anónimamente
y tiene AMD64/ARM64. Si falla, no genera el ZIP de entrega.

Conservar el vínculo de los paquetes al repositorio para que su workflow tenga
permisos de publicación. Si aparece un error de permisos en Actions, revisar
**Package settings > Manage Actions access** y conceder acceso al repositorio.
Los artefactos de Actions de un repositorio privado no son una descarga pública;
el responsable descarga el ZIP y lo comparte mediante el canal de distribución.

Mantener Git privado restringe el acceso al repositorio y su historial. Las imágenes
públicas contienen los archivos que se copian al contenedor; en particular, la
imagen backend incluye el código Python de la aplicación y este puede extraerse.

Referencia: [Visibilidad y acceso en GitHub Packages](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).

Los seis builds son jobs independientes, con caché separada por imagen y arquitectura.
El workflow permite hasta seis construcciones simultáneas; los límites de concurrencia
y la disponibilidad de runners de la cuenta pueden dejar algunos jobs en cola.
Las pruebas de instalación esperan a que terminen todos los builds y la publicación
de manifiestos/ZIP espera a que pasen ambas arquitecturas.

El workflow obtiene `KOSMO_REGISTRY` del propietario del repositorio e incluye el
mismo registro en el ZIP. El enlace de «Acerca de» se configura con el repositorio
donde se ejecuta Actions.

## Empaquetar manualmente

Desde la raíz, en un equipo del responsable con Python:

```text
python docker/package_install.py --version v1.0.0 --registry ghcr.io/propietario --github-client-id CLIENT_ID_PUBLICO
```

Genera `dist-install/kosmo-v1.0.0.zip` y `.zip.sha256`. No necesita ejecutar la
aplicación ni leer `.env.docker`. Usa una lista explícita de archivos y normaliza
los saltos de línea de los scripts Unix. El usuario final no necesita Python.

## Validación antes de grabar

Los resultados locales y su alcance están documentados en [VALIDATION.md](VALIDATION.md).

```text
python -m unittest discover -s docker/tests -v
```

Para probar una entrega ya publicada (con Python y Docker en el equipo del responsable):

```text
docker pull ghcr.io/propietario/kosmo-frontend:v1.0.0
docker pull ghcr.io/propietario/kosmo-backend:v1.0.0
docker pull ghcr.io/propietario/kosmo-codegen-runner:v1.0.0
python docker/smoke_install.py --version v1.0.0 --registry ghcr.io/propietario --github-client-id CLIENT_ID_PUBLICO
```

La prueba crea una instalación temporal con nombre `kosmo-smoke-*` y puerto libre;
registra dos usuarios sintéticos, prueba SSR/assets/API, crea/lee un documento,
renueva sesión, comprueba aislamiento por propietario, arranca un runner real,
verifica herramientas y workspace compartido, ejecuta los scripts de estado/respaldo/
detención y recrea los contenedores para comprobar persistencia. Comprueba también
que el respaldo de PostgreSQL es legible y conserva las claves de la instalación.
Elimina exclusivamente sus propios contenedores y volúmenes al terminar.
No usa claves reales de IA ni datos del entorno de desarrollo.

La prueba de generación con LLM requiere una clave y configuración de agentes;
realizarla manualmente con una cuenta de prueba antes de presentar el video.
El pipeline prueba ambas arquitecturas en runners Linux nativos. Las pruebas físicas
de Docker Desktop en Windows/macOS y de Engine en Kali deben documentarse al hacer
la validación con los participantes; no se pueden inferir solamente de un build.

## Arquitectura y mantenimiento

El Compose raíz sigue siendo el entorno de desarrollo. El paquete de instalación
usa `install/compose.yaml` y no monta código del repositorio. Frontend y backend
comparten una versión de publicación; PostgreSQL conserva su versión mayor 16.

La interfaz se publica en `127.0.0.1:3000` (`KOSMO_PORT`) y la API en
`127.0.0.1:8000` (`KOSMO_API_PORT`). GitHub utiliza OAuth Device Flow, sin callback
ni Client Secret, en Docker y consola. El ZIP incluye el Client ID público
configurado en Actions. El backend lo lee de `GITHUB_CLIENT_ID`.
[Configuración de la OAuth App](GITHUB_DEVICE_FLOW.md).

El daemon `docker:29-dind` guarda su cache en un volumen propio y comparte
`/workspaces` con el backend. El runner recibe únicamente el subdirectorio del
proyecto, preservando la jerarquía usuario/proyecto. La API de Docker está en una
red de servicios y no publica puertos en el host. El daemon dedicado requiere
modo privilegiado, pero no monta el socket de Docker del host. No constituye una
garantía absoluta frente a escapes de contenedores; revisar otra arquitectura si
se convierte en un servicio público multiusuario.

No distribuir secretos comunes. Cada instalación conserva su `.env.docker` y sus
volúmenes. No regenerar la clave de cifrado en actualizaciones. Los respaldos
incluyen datos y configuración y nunca deben adjuntarse al ZIP público.

Referencias oficiales:

- [Multi-platform builds en Actions](https://docs.docker.com/build/ci/github-actions/multi-platform/)
- [GHCR, permisos y publicación](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Docker-in-Docker oficial](https://hub.docker.com/_/docker)
- [Servidor HTTP y streaming de Bun](https://bun.sh/docs/runtime/http/server)
