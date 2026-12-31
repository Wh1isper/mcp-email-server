---
title: "Primeros pasos"
description: "Añade una cuenta de correo desde la interfaz local o la CLI, conecta tu cliente MCP y comprueba IMAP y SMTP antes de habilitar el envío."
---

Configura una cuenta de correo y conéctala a un cliente MCP mediante `stdio`. Para añadir varias cuentas o ajustar el servidor, consulta la [configuración](/es/configuration/).

## Requisitos {#requirements}

- Python 3.11 o posterior. El código de este repositorio se prueba con las versiones 3.11 a 3.15.
- Credenciales IMAP de la cuenta y, si quieres enviar correo, credenciales SMTP. Consulta los [ajustes de tu proveedor](/es/providers/).
- Un cliente compatible con MCP.

La opción recomendada es [uv](https://docs.astral.sh/uv/): con `uvx` puedes ejecutar la última versión publicada en PyPI sin instalarla de forma permanente.

## Configura una cuenta en la interfaz local {#configure-an-account-with-the-ui}

Ejecuta esto en tu terminal:

```bash
uvx mcp-email-server@latest ui
```

Deja la terminal abierta mientras usas la pestaña del navegador. El servidor de gestión solo escucha en `127.0.0.1` y abre un enlace de un solo uso. Con `--no-open`, el enlace se muestra en la terminal conectada; con `--port PUERTO`, eliges el puerto local. No compartas ese enlace ni las credenciales en el chat ni a través de MCP.

Cambia el idioma desde la barra superior sin perder los cambios sin guardar. **Automático (idioma del navegador)** selecciona el primer idioma compatible según las preferencias del navegador y, si no encuentra ninguno, muestra la interfaz en inglés. Para conservar una elección manual entre sesiones, usa el mismo perfil del navegador y el mismo puerto mediante `--port PUERTO`; por defecto se elige un puerto temporal en cada inicio.

1. Ve a **Cuentas → Añadir cuenta**. Selecciona tu proveedor o escribe tu dirección para que la interfaz reconozca el dominio. Si usas un dominio de empresa, elige el proveedor de forma explícita para aplicar sus ajustes. Consulta la **Guía de configuración** para obtener la contraseña, la contraseña de aplicación o el código de autorización que corresponda. El primer inicio prepara el almacenamiento local privado. Si se detectan ajustes previos, puedes revisarlos y copiarlos con **Importar ajustes anteriores**.
2. Revisa el **Servidor de entrada**. Si quieres enviar correo, abre **Correo saliente (SMTP)**, marca **Activar envío** e introduce la credencial de ese servicio. Añade al menos un destinatario en **Ajustes → Acceso y seguridad → Destinatarios permitidos**. Mientras la lista esté vacía, el envío seguirá bloqueado.
3. Guarda la cuenta. Para cambiar una credencial, abre **Contraseña**. Desde **Permisos y etiquetas** puedes personalizar los permisos y configurar el buzón de borradores o las etiquetas IMAP. **Ajustes → Diagnóstico y configuración** muestra las comprobaciones locales de cuentas y búsquedas. Comprueba el inicio de sesión con el proveedor mediante [la CLI](/es/getting-started/#verify-the-connection).

Los catálogos gestionados nuevos bloquean los adjuntos de archivos locales. En **Configuración → Acceso y seguridad → Adjuntar archivos de este servidor**, elige **Solo directorios autorizados** y añade una carpeta específica. [Adjuntar archivos de este servidor](/es/security/#local-attachment-sources)

### Ejecución desde el repositorio {#version-availability}

Ejecuta `uv sync` y después `uv run mcp-email-server ui`. Para conectar el cliente MCP a esa misma copia, usa `uv run --directory /ruta/absoluta/a/mcp-email-server mcp-email-server stdio`. Mantén la interfaz, la CLI y el proceso MCP en la misma versión, sobre todo si se va a migrar el esquema del catálogo local.

## Configura una cuenta con la CLI en modo gestionado {#configure-an-account-with-the-managed-cli}

Si no tienes navegador o quieres elegir la ubicación del catálogo SQLite, instala el ejecutable en una ruta estable y ejecuta:

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add trabajo \
  --email usuario@example.com \
  --full-name "Nombre de ejemplo" \
  --imap-host imap.example.com
mcp-email-server account test trabajo incoming
```

Introduce la contraseña en tu propia terminal cuando se te solicite; no la incluyas en los argumentos del comando. `account test` es un diagnóstico de conectividad cuyo resultado puede leer un agente; ejecutarlo no autoriza otras operaciones de gestión.

El modo gestionado exige las [protecciones del sistema de archivos](/es/security/#managed-credential-storage): comprobaciones de propietario, permisos e identidad, acceso sin seguir enlaces y bloqueo en POSIX; una ruta con letra de unidad en un volumen NTFS local fijo y comprobaciones de identidad, puntos de reanálisis y DACL mediante identificadores abiertos en Windows. El modo gestionado no recurre al TOML en texto plano ni a comprobaciones más débiles. Una instalación nueva selecciona este modo de inmediato, salvo que detecte una configuración v1 que deba revisarse antes de importar. Si `config status` indica que hay que reiniciar, reinicia el cliente MCP. Consulta la [configuración desde la CLI](/es/configuration/#managed-cli-setup) para añadir SMTP, usar la entrada estándar, ejecutar diagnósticos o volver al modo heredado.

## Configura el cliente MCP {#configure-the-mcp-client}

Añade esta definición del servidor a la configuración del cliente y reinícialo:

```json
{
  "mcpServers": {
    "mcp-email-server": {
      "command": "uvx",
      "args": ["mcp-email-server@latest", "stdio"]
    }
  }
}
```

Este formato funciona con [Claude Desktop](/es/clients/claude-desktop/) y otros clientes que usan `mcpServers`. Para instalar el complemento o registrar el servidor por `stdio` directamente desde la terminal, consulta las guías de [Claude Code](/es/clients/claude-code/) y [Codex](/es/clients/codex/). También puedes conectar [OpenClaw](/es/clients/openclaw/). Gestiona siempre las cuentas y sus credenciales en la interfaz local o en tu propia terminal.

### Cursor {#cursor}

Guarda la entrada JSON en `~/.cursor/mcp.json` para todos los proyectos o en `.cursor/mcp.json` en la raíz del proyecto actual. Si el archivo existe, añade la entrada a `mcpServers` sin borrar otras. Vuelve a cargar Cursor y comprueba que `mcp-email-server` figure en la lista de servidores MCP. La [guía de Cursor](https://cursor.com/guides/coding-agent-mcp) explica el alcance de cada archivo.

### Hermes Agent {#hermes-agent}

Consulta la [guía de Hermes Agent](/es/clients/hermes-agent/) para configurar el YAML local, volver a cargar los servidores con `/reload mcp` y comprobar varias cuentas con resultados breves.

## Comprueba la conexión {#verify-the-connection}

1. Tras reiniciar el cliente, pídele que enumere las cuentas de correo con `list_available_accounts`. Elige una con `can_receive=true`; para enviar, comprueba también `can_send=true`. Si la lista está vacía, configura la cuenta tú mismo. El agente no debe pedirte credenciales.
2. Pide al cliente que muestre los mensajes recientes de esa cuenta mediante `list_emails_metadata`. Conecta solo un cliente de confianza: podrá ver los datos de correo que recupere.
3. Si has configurado SMTP en modo gestionado, ejecuta `mcp-email-server account test CUENTA outgoing` con el alias de la cuenta. La prueba se autentica, presenta la dirección configurada de la cuenta en `MAIL FROM` y reinicia la transacción sin `RCPT TO` ni `DATA`. No envía ningún mensaje ni garantiza la entrega final. La interfaz web no tiene botón ni ruta para probar el acceso al proveedor. Antes de enviar, añade el destinatario a la lista de permitidos: `send_email` aparece siempre en el catálogo MCP, aunque el envío esté bloqueado.

Si la cuenta aparece pero una operación falla, comprueba el servidor, el puerto, el modo TLS, el nombre de usuario y la credencial de IMAP o SMTP. Consulta la [guía de resolución de problemas](/es/troubleshooting/).

## Actualiza a Local Email App V2 {#upgrading-to-local-email-app-v2}

La versión 0.16.0 de PyPI y las anteriores exponían `add_email_account`, una herramienta MCP que aceptaba credenciales y escribía la configuración TOML heredada. V2 la elimina sin sustituirla por otra herramienta MCP. Desde entonces, solo el usuario puede gestionar las cuentas y las credenciales mediante la interfaz local autenticada o la CLI interactiva. Antes de actualizar, elimina las llamadas de las instrucciones, las automatizaciones y las listas de herramientas permitidas. Después, reinicia cada cliente MCP para actualizar `tools/list`.

Las cuentas TOML siguen disponibles en modo `legacy`. Para pasar al modo gestionado, prepara el catálogo de destino, revisa la vista previa de `config import-legacy`, confirma la importación y prueba las cuentas. Reinicia el cliente cuando se te indique. La vista previa incluye la configuración efectiva del entorno y sus reglas de precedencia sin leer ni mostrar los valores de las credenciales. La importación solo los lee tras la confirmación y nunca modifica el TOML ni las entradas del llavero de origen. La preparación mantiene activo el modo heredado; el cambio automático solo se produce tras una importación completa y satisfactoria, sin tipos de cuenta incompatibles. Consulta el [procedimiento de importación](/es/configuration/#import-stored-legacy-configuration).

### Actualiza un catálogo gestionado existente {#upgrading-an-existing-managed-catalog}

Los catálogos gestionados de las versiones v3 a v10 se migran a v11 en el primer acceso de la versión nueva. Se conserva la configuración: no hace falta volver a introducir los datos de las cuentas. Se conserva la elección explícita de guardar o no una copia en Enviados. Detén todos los procesos que usen el catálogo, guarda una copia coherente y privada y actualiza juntos la interfaz, la CLI y el servidor MCP. Las versiones anteriores no pueden leer v11; reinstalar solo el paquete anterior no revierte la migración. Consulta los [pasos de actualización](/es/configuration/#upgrading-a-managed-catalog-to-v9). Las cuentas heredadas de TOML o del entorno no cambian de modo automáticamente.

Si recibes correo OpenPGP/MIME, consulta [cómo descifrarlo localmente](/es/configuration/#local-pgpmime-decryption). La opción es solo para clientes `stdio` locales de confianza.

## Instala el paquete de forma permanente {#install-the-package-permanently}

Como alternativa a `uvx`, instala el paquete en un entorno de Python gestionado:

```bash
pip install mcp-email-server
mcp-email-server ui
```

En `mcpServers`, usa `"command": "mcp-email-server"` y `"args": ["stdio"]`. Si el ejecutable no está en el `PATH` del cliente, pon la ruta absoluta en `command`. Para localizarlo, usa `which mcp-email-server` o, en Windows, `where.exe mcp-email-server`.

En Windows, guarda el catálogo gestionado y los archivos que determinan la configuración activa en un directorio validado de una unidad NTFS local fija, no directamente en la raíz de la unidad. No se admiten las rutas UNC, unidades de red, volúmenes FAT/exFAT, espacios de nombres de dispositivos ni flujos de datos alternativos. Consulta [los requisitos de almacenamiento de Windows](/es/security/#windows-filesystem-boundary).

## Ejecuta la imagen oficial de contenedor {#run-the-official-container-image}

A partir de la versión 1.6.2, las imágenes para Linux `amd64` y `arm64` se publican en `ghcr.io/wh1isper/mcp-email-server`. La antigua imagen `ghcr.io/ai-zerolab/mcp-email-server` ya no se actualiza desde este repositorio. Fija una etiqueta de versión para controlar las actualizaciones o usa `latest` para seguir la última versión publicada:

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

El punto de entrada es `mcp-email-server` y el comando predeterminado, `stdio`. Mantén abierta la entrada estándar con `-i` en el cliente MCP:

```json
{
  "mcpServers": {
    "mcp-email-server": {
      "command": "docker",
      "args": [
        "run",
        "--rm",
        "-i",
        "--env-file",
        "/ruta/absoluta/a/mcp-email-server.env",
        "ghcr.io/wh1isper/mcp-email-server:1.6.2"
      ]
    }
  }
}
```

Para usar `[variables de entorno]`, consulta [la referencia](/es/configuration/#environment-variable-reference). Guarda el archivo fuera del repositorio, con permisos restrictivos. No pases credenciales como argumentos de compilación de Docker ni las incluyas en capas de la imagen. Las cuentas definidas solo mediante variables de entorno no requieren almacenamiento persistente en el contenedor.

En un host Docker POSIX, puedes usar la CLI gestionada con un directorio privado montado y el UID y GID numéricos del usuario del host. Así la base no queda bajo la propiedad de `root`:

```bash
install -d -m 700 "$HOME/.config/mcp-email-server-container"
docker run --rm -it \
  --user "$(id -u):$(id -g)" \
  --env HOME=/config \
  --env MCP_EMAIL_SERVER_CONFIG_PATH=/config/config.toml \
  --mount "type=bind,src=$HOME/.config/mcp-email-server-container,dst=/config" \
  ghcr.io/wh1isper/mcp-email-server:1.6.2 \
  config init --database /config/managed.sqlite3
```

Reutiliza el mismo usuario, las mismas variables y el mismo montaje para los comandos `account` y para iniciar el servidor. El modo gestionado rechaza directorios de otros propietarios. La interfaz de gestión escucha solo en la dirección local del contenedor: publicar un puerto no permite acceder a ella de forma remota. Ejecuta la interfaz en el host o usa la CLI gestionada en el contenedor. Para configurar Streamable HTTP, consulta [los transportes y sus requisitos de red](/es/transports/#reverse-proxies) antes de exponer el servicio fuera del equipo.

## Configura el servidor sin interfaz {#configure-without-the-ui}

Para equipos sin navegador, usa preferentemente la [CLI en modo gestionado](/es/getting-started/#configure-an-account-with-the-managed-cli). En contenedores y sistemas de CI que requieran compatibilidad heredada, una cuenta IMAP definida en el entorno utiliza `MCP_EMAIL_SERVER_ACCOUNT_NAME`, `MCP_EMAIL_SERVER_EMAIL_ADDRESS`, `MCP_EMAIL_SERVER_IMAP_HOST` y `MCP_EMAIL_SERVER_PASSWORD`. Añade `MCP_EMAIL_SERVER_SMTP_HOST` si quieres configurar SMTP; los permisos y la lista de destinatarios siguen aplicándose.

`credential_storage` no protege las credenciales que pongas en el JSON del cliente o en el entorno. Inyéctalas mediante la función de gestión de secretos de tu plataforma; si necesitas un archivo con valores literales, restringe su acceso y mantenlo fuera del control de versiones y de los registros de diagnóstico. Consulta la [referencia de variables](/es/configuration/#environment-variable-reference) y usa la importación revisada si quieres pasar estas cuentas al modo gestionado.

## Siguientes pasos {#next-steps}

- [Configura varias cuentas o ajusta TLS](/es/configuration/).
- [Revisa las herramientas MCP disponibles](/es/tools/).
- [Limita los remitentes y destinatarios](/es/security/#recipient-allowlist).
- Para enviar con un alias, añádelo en **Datos de la cuenta → Direcciones de envío**. Consulta cómo [configurar las direcciones de envío](/es/configuration/#sender-addresses).
