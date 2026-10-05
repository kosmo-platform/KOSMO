# GitHub Device Flow en KOSMO

La OAuth App la registra una sola vez el responsable de KOSMO. Los usuarios del
instalador no crean apps ni introducen tokens: conectan su cuenta, copian el código,
lo introducen en GitHub y autorizan KOSMO. La app detecta la aprobación automáticamente.

## Registro de la app (solo el responsable)

En https://github.com/settings/applications/new completa:

| Campo | Valor |
| --- | --- |
| Application name | KOSMO |
| Homepage URL | https://github.com/CesarPantoja1 |
| Application description | KOSMO conecta tus repositorios de GitHub para sincronizar especificaciones y publicar el código generado. |
| Redirect URI | http://localhost:8000/api/v1/github/oauth/callback |
| Allow wildcard matching | Desmarcado |
| Enable Device Flow | Marcado |
| Expire user access tokens | Desmarcado |

El Redirect URI completa el formulario, pero Device Flow no lo utiliza. No generes
un Client Secret. El Client ID público actual es `Ov23liVKBmHHgKKF9vld`. Está en el
backend, ambos Compose y las plantillas; `GITHUB_CLIENT_ID` permite usar otra app.
No necesitas un secret de GitHub Actions para esta conexión. `GITHUB_TOKEN` del
workflow solo publica imágenes y no sustituye la autorización de cada usuario.

KOSMO conserva por ahora tokens sin caducidad programada, como el flujo anterior.
Si activas la expiración en GitHub, KOSMO rechazará la conexión con un mensaje claro:
no se almacena un token que dejaría de funcionar a las ocho horas. Implementar
renovación de estos tokens es un cambio separado. Los tokens siguen siendo revocables
desde GitHub; si revocas la app, el usuario debe volver a conectar.

Referencia oficial: https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app
y https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps#device-flow

## Protocolo y operaciones Git

- `POST /api/v1/github/oauth/device/start`: requiere sesión de KOSMO; pide códigos
  a GitHub. Devuelve un identificador opaco, código visible, URL verificada,
  caducidad e intervalo. El `device_code` queda solo en memoria del backend.
- `POST /api/v1/github/oauth/device/poll`: recibe `authorization_id`, exige el mismo
  usuario y respeta el intervalo de GitHub. Responde `pending`, `authorized`,
  `denied` o `expired`, sin tokens. `slow_down` aumenta la espera al menos 5 segundos.
- `POST /api/v1/github/oauth/device/cancel`: descarta únicamente el intento del
  usuario autenticado. Reintentar reemplaza su intento anterior. Desconectar
  descarta el intento pendiente y elimina la credencial almacenada.
- La autorización pide `repo`, `read:user` y `workflow`: repositorios públicos y
  privados, perfil y publicación de archivos `.github/workflows` generados.
- El token se guarda mediante `ApiKeysService`, cifrado por usuario. Listar/crear
  repositorios, validar vínculos, sincronizar especificaciones, clonar y publicar
  workspaces del codegen siguen leyendo esa misma credencial. No cambia el esquema
  de base de datos ni se borran los vínculos existentes de proyectos.
- Los endpoints de callback/authorize anteriores se eliminan. No hay popups,
  `postMessage`, Client Secret ni dependencia de un puerto de retorno.

Los intentos pendientes son temporales y usan el proceso único de Uvicorn de la
instalación actual. Reiniciar el backend exige pedir otro código. Antes de desplegar
varios workers/réplicas, debe compartirse este estado y el bloqueo de polling en un
almacenamiento común. Los tokens ya guardados persisten en PostgreSQL.

## Comprobación manual de una entrega

1. Crear una instalación con el ZIP nuevo e iniciar sesión en KOSMO.
2. Conectar desde Ajustes → Integraciones: copiar el código, introducirlo en GitHub
   y autorizar KOSMO; comprobar el nombre de la cuenta conectada.
3. Crear un repositorio privado desde configuración del proyecto y vincularlo.
4. Hacer push de especificaciones desde el panel de Git y después pull.
5. Configurar un proveedor de IA, activar sincronización GitHub y generar código:
   comprobar clone/preparación del workspace y el commit en el repositorio.
6. Cancelar un intento y probar otro; denegar en GitHub y verificar el mensaje.
7. Cambiar el puerto local o usar consola: la autorización sigue funcionando.

Las pruebas automatizadas simulan GitHub sin credenciales reales. La comprobación
con una cuenta real y la generación con un proveedor de IA requieren autorización
del usuario y sus claves configuradas dentro de KOSMO.
