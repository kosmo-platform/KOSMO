# `app/core` — configuración y utilidades transversales

## Responsabilidades

- `config.py`: configuración tipada cargada de variables de entorno.
- `crypto.py`: cifrado, descifrado y enmascarado de claves de proveedores.
- `errors.py`: construcción uniforme de errores HTTP.

## Reglas críticas

- No leas ni expongas valores secretos fuera del punto que los necesita; nunca agregues valores a este archivo ni a pruebas.
- Declara una nueva variable de entorno en la configuración tipada y en `.env.example`, nunca como literal disperso.
- Usa `http_error()` para respuestas de dominio previsibles. Mantén los mensajes aptos para clientes, sin detalles internos ni secretos.
- Cualquier cambio criptográfico debe preservar la posibilidad de leer datos ya almacenados o incluir una migración/rotación planificada.
