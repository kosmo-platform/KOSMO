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

## Activación en GitHub (una vez)

1. Subir estos archivos al repositorio. El workflow está en `.github/workflows/cd.yml`.
2. Habilitar GitHub Actions si está desactivado. Las políticas del repositorio/organización
   deben permitir `packages: write` y los runners `ubuntu-24.04`/`ubuntu-24.04-arm`.
3. El workflow utiliza `GITHUB_TOKEN`; no necesita un PAT personal para publicar.
4. Esperar el primer workflow completo. En Packages, abrir `kosmo-frontend`,
   `kosmo-backend` y `kosmo-codegen-runner` y cambiar su visibilidad a **Public**.
   La visibilidad del repositorio no convierte automáticamente las imágenes en públicas.
5. Para la primera entrega estable, crear/push un tag `v1.0.0`. Esperar que termine
   el workflow de ese tag antes de distribuir su instalador.
6. Descargar el artefacto `kosmo-installer-v1.0.0` de Actions. Dentro están el ZIP
   distribuible y su checksum. El ZIP de artefactos de GitHub puede envolver estos
   dos archivos: compartir el ZIP `kosmo-v1.0.0.zip` contenido, no confundir ambos.

Los pushes a `main` producen `sha-COMMIT` y `edge`. Los tags `vX.Y.Z` producen la
versión estable correspondiente. Los PR solo ejecutan las verificaciones y no
publican imágenes. No se actualizan automáticamente las instalaciones de usuarios.
El ZIP referencia una versión exacta común a las tres imágenes. Un fallo de build
o smoke test impide publicar esa entrega y su paquete.

Los seis builds son jobs independientes, con caché separada por imagen y arquitectura.
El workflow permite hasta seis construcciones simultáneas; los límites de concurrencia
y la disponibilidad de runners de la cuenta pueden dejar algunos jobs en cola.
Las pruebas de instalación esperan a que terminen todos los builds y la publicación
de manifiestos/ZIP espera a que pasen ambas arquitecturas.

Para otro propietario de repositorio, el workflow calcula su registro automáticamente.
Cambiar también `KOSMO_REGISTRY` en `install/.env.example` antes de distribuir; este
proyecto está configurado para `ghcr.io/cesarpantoja1`.

## Empaquetar manualmente

Desde la raíz, en un equipo del responsable con Python:

```text
python docker/package_install.py --version v1.0.0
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
docker pull ghcr.io/cesarpantoja1/kosmo-frontend:v1.0.0
docker pull ghcr.io/cesarpantoja1/kosmo-backend:v1.0.0
docker pull ghcr.io/cesarpantoja1/kosmo-codegen-runner:v1.0.0
python docker/smoke_install.py --version v1.0.0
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
