# Validación de la distribución

Validación local del 2 de octubre de 2026, desde Windows con Docker Desktop y
contenedores Linux AMD64. Las tres imágenes se construyeron desde los Dockerfiles
de este cambio con la etiqueta local `local-test`; no se publicaron en GHCR.

## Comprobaciones realizadas

- Build de frontend de producción, backend y runner: correcto.
- Instalación aislada desde el ZIP sobre PostgreSQL vacío: correcta.
- SSR, assets de hidratación, encabezados de seguridad y API por el mismo origen:
  correctos mediante solicitudes HTTP.
- Registro local, creación/lectura de proyecto y documento, renovación de sesión:
  correctos.
- Acceso al documento por otro usuario: rechazado con 404.
- Runner real dentro del daemon dedicado: Python, Node, Bun, uv y opciones de
  OpenCode disponibles; lectura/escritura del workspace usuario/proyecto compartido.
- Script PowerShell empaquetado: inicio con imágenes descargadas, estado, respaldo
  y detención correctos. El inicio conserva la configuración existente.
- Generación de configuración mediante el contenedor oficial de Python: correcta;
  el equipo del usuario no necesita Python instalado.
- SDK Docker del backend conectado al daemon dedicado e imagen runner disponible.
- Respaldo PostgreSQL legible por `pg_restore`; archivo de workspaces presente y
  copia de configuración idéntica a la instalación.
- Recreación de todos los contenedores conservando los volúmenes: documento,
  sesión y archivo del runner conservados.
- 4 pruebas de empaquetado/configuración y 15 pruebas de runtime: correctas.
- 14 pruebas de sesión en modo desarrollo y 14 en modo API del mismo origen:
  correctas.
- Lint frontend: sin errores; 22 advertencias preexistentes.
- Sintaxis PowerShell/Bash y workflow revisado con `actionlint`: correctos.

La prueba utiliza contenedores y volúmenes temporales propios; no modifica los
datos de desarrollo ni utiliza claves reales de proveedores de IA.

## Validación pendiente al publicar

El workflow está configurado para construir y ejecutar la instalación en AMD64 y
ARM64 Linux nativos. Estos jobs se ejecutarán cuando se suban los cambios a GitHub;
no se consideran completados por la validación local.

Antes de grabar la entrega definitiva, completar la lista de `install/VIDEO.md` en
otro equipo. Confirmar las imágenes públicas, la primera descarga con el comando
`start`, el sistema operativo y CPU del participante y una generación real con
su proveedor de IA. No se ha ejecutado una generación con LLM ni una prueba física
en macOS/Kali durante esta validación.
