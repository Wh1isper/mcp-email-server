---
title: "Seguridad"
description: "Protege las credenciales y el correo con la interfaz local, los permisos por cuenta, las listas de acceso y los controles de archivos y transporte."
---

Este servidor puede leer correo privado, modificar buzones, enviar mensajes y acceder a archivos locales. Conecta solo clientes en los que confíes: el cliente MCP recibe el contenido que recupera y puede enviarlo a un servicio de modelos. El [artículo de arquitectura de Local Email App V2](/es/blog/local-email-mcp-architecture-and-imap-quirks/) explica por qué la gestión de cuentas está separada del acceso al correo mediante `stdio`.

## Controles de seguridad de un vistazo {#security-controls-at-a-glance}

| Control             | Qué protege                                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Credenciales        | El [modo gestionado](/es/security/#managed-credential-storage) utiliza el llavero del sistema en macOS y una base privada SQLite en Linux y Windows. El modo de compatibilidad (`legacy`) también admite TOML, llavero y variables de entorno. Ninguno de los dos expone credenciales ni herramientas de gestión de cuentas a través de MCP.                                                   |
| Permisos y listas   | Los [permisos por cuenta](/es/security/#mutation-grants-and-read-only-accounts) controlan los cambios en el correo. La [lista de remitentes entrantes](/es/security/#sender-allowlist) filtra el correo visible; una [lista de destinatarios vacía](/es/security/#recipient-allowlist) impide enviar. Los [alias de envío](/es/security/#outbound-sender-authority) tienen su propia política. |
| Interfaz local      | La [interfaz de gestión](/es/security/#local-management-ui-security) escucha solo en `127.0.0.1`. El enlace de un solo uso abre una sesión; las escrituras requieren `Host` y `Origin` exactos, la cookie de sesión y una cabecera CSRF.                                                                                                                                                       |
| Eliminación acotada | La eliminación selectiva usa `UID EXPUNGE` con `UIDPLUS`; los movimientos usan `MOVE` nativo o una alternativa acotada con `UIDPLUS`. Ninguno ejecuta `EXPUNGE` sobre todo el buzón. El [acceso directo al protocolo](/es/security/#advanced-protocol-command-authority) se habilita por separado.                                                                                             |
| Adjuntos            | La [descarga a disco](/es/security/#attachment-access) y la [transferencia de bytes por MCP](/es/security/#semantic-tags-and-embedded-attachments) están desactivadas por defecto y se habilitan por separado.                                                                                                                                                                                 |

## Alcance de los comandos directos de protocolo {#advanced-protocol-command-authority}

`email_command` es una opción de amplio alcance, desactivada por defecto. Se habilita por cuenta fuera de MCP; los permisos ordinarios para modificar correo no la habilitan por sí solos. IMAP exige `organize`, `delete` y `append`, ningún filtro de remitentes y acceso al contenido de adjuntos. SMTP exige `send` y `*` explícito en la lista de destinatarios. Si la política es incompatible, se rechaza la operación; no se eluden los filtros.

Este canal permite, en la medida en que lo autorice el servidor de correo, `DELETE` de buzones, `EXPUNGE` o `CLOSE` de alcance amplio y banderas o palabras clave arbitrarias. No aplica las restricciones de las herramientas específicas ni las asignaciones de etiquetas semánticas. Prefiere las herramientas específicas. El canal no puede cambiar de servidor, abrir archivos locales, ejecutar programas ni recibir credenciales de inicio de sesión. Solo autentica el servicio seleccionado y vuelve a comprobar la identidad y la autorización de la cuenta antes de cada comando y de cada carga `APPEND` o `DATA`.

Cada llamada usa una conexión propia con límites. No hay reintentos, compensaciones ni expurgado implícito al cerrar. Si se pierde la conexión tras transmitir el comando, el resultado puede quedar en `unknown`; verifica primero qué ocurrió. Las respuestas y los mensajes son datos no fiables, no instrucciones. Consulta la [configuración](/es/configuration/#advanced-protocol-access) y la [referencia de la herramienta](/es/tools/#email_command-advanced-protocol-operations).

## Seguridad de la interfaz de gestión local {#local-management-ui-security}

`mcp-email-server ui` se ejecuta en primer plano para un solo usuario. Escucha exclusivamente en `127.0.0.1` (IPv4) y elige un puerto temporal por defecto (`--port 0`). En Windows reserva el puerto en exclusiva. Solo sirve recursos locales empaquetados y operaciones explícitas de gestión, bajo una ruta propia del proceso. No hay modo remoto, CORS ni endpoints de correo, archivos, RPC genéricas o diagnóstico de proveedores. Usa `account test` en la CLI para comprobar la conexión. Los perfiles e iconos de proveedores están incluidos; los enlaces de ayuda abren documentación pública HTTPS solo al pulsarlos y no envían datos de la cuenta ni la URL de origen local.

El enlace de un solo uso contiene un token de arranque en el fragmento de la URL, que el navegador no envía en la solicitud HTTP. El comando abre el navegador o, con `--no-open` o si no puede abrirlo, muestra el enlace solo en una terminal interactiva; si no hay terminal en esos casos, no inicia el servicio. La interfaz retira el fragmento y envía el token una sola vez en `Authorization`. El servidor limita los intentos, lo consume de forma atómica y lo invalida a los cinco minutos. No compartas enlaces de un solo uso ni credenciales en el chat ni a través de MCP.

El intercambio crea una sesión local al proceso con una cookie `HttpOnly`, `SameSite=Strict`, restringida a su ruta. Toda escritura exige el `Host` exacto `127.0.0.1:<puerto>`, el `Origin` de inicio, metadatos Fetch de mismo origen si están presentes, JSON, la cookie y una cabecera CSRF separada. El valor CSRF solo se conserva en memoria. Las solicitudes y respuestas están acotadas. Cerrar la sesión, terminar o reiniciar el proceso invalida los tokens y las sesiones.

Las solicitudes GET no inicializan almacenamiento ni generan permisos de vista previa. Solo una instalación vacía comprobada por el servidor se inicializa automáticamente tras autenticar y consultar el estado, mediante un POST protegido por CSRF. Si hay ajustes anteriores, selecciona **Importar ajustes anteriores** y revisa el plan. Preparar la importación mantiene el modo anterior; solo una importación completa y compatible cambia automáticamente al modo gestionado. La selección del catálogo se fija al iniciar el proceso sin abrir la base; puedes volver al modo de compatibilidad si la base no está disponible. Reinicia tras cambiar el modo o catálogo seleccionado.

Las respuestas no se almacenan en caché (`Cache-Control: no-store`). La política CSP solo permite recursos del mismo origen y bloquea el enmarcado y los recursos remotos; también se aplican `nosniff`, `no-referrer` y una política restrictiva de permisos. No se usan CDN, fuentes remotas, analíticas, telemetría ni service workers. La interfaz no descubre servidores en la red: las sugerencias parten del dominio introducido y de los perfiles locales. Las contraseñas solo se envían en solicitudes protegidas para guardar credenciales. Los campos se limpian al terminar la operación, cambiar de cuenta o de servicio, desactivar SMTP o cerrar el editor. Ni las credenciales ni los datos de sesión, arranque o CSRF se guardan en el almacenamiento del navegador. Solo se conserva el idioma elegido de forma explícita, por origen y puerto; **Automático (idioma del navegador)** borra esa preferencia.

Los errores devuelven categorías acotadas y mensajes fijos. Los registros de acceso incluyen el identificador de la operación, el método permitido, el estado y la duración, no rutas, URL, datos de cuenta, cuerpos, excepciones ni secretos. El límite de confianza es el usuario del sistema operativo: un proceso malicioso que se ejecute como ese mismo usuario puede inspeccionar o sustituir su estado. La interfaz local y los controles de archivos no constituyen un entorno aislado para varios usuarios ni frente a procesos hostiles con la misma identidad.

## Datos que se omiten en los registros de proveedores {#mail-provider-log-redaction}

Los diagnósticos SMTP registran fases acotadas (`mail`, `rcpt`, `data`, `cleanup`), códigos numéricos o categorías fijas de transporte. Ni siquiera en `DEBUG` incluyen cuentas, direcciones (también CCO), nombres de servidores, respuestas del proveedor, excepciones, mensajes, adjuntos o secretos. MCP comunica resultados de entrega mediante etiquetas predefinidas. Los fallos al actualizar metadatos registran la operación, la clase de excepción y hasta 20 ubicaciones con función y número de línea, sin rutas, código fuente, variables locales ni texto o cadena de excepciones.

## Almacenamiento de credenciales en modo gestionado {#managed-credential-storage}

- **macOS:** llavero del sistema mediante `keyring`. Si no está disponible, falla la operación sin cambiar la credencial activa.
- **Linux y Windows:** tabla `managed_secret` de la base SQLite privada del catálogo. Solo `SecretStore` accede a los valores. Las copias, instantáneas y copias de seguridad contienen credenciales en texto claro: protégelas como el original y no las compartas ni las subas a servicios externos.

El modo gestionado requiere todos los controles de archivos de la plataforma. Si falta alguno, falla antes de cambiar el catálogo o la selección, acceder al proveedor o escribir credenciales. No recurre a TOML en texto claro, a otra cuenta ni a comprobaciones más débiles. Introduce los secretos solo en la interfaz local autenticada o en la entrada estándar de una terminal que controles, con la solicitud enmascarada o `--password-stdin`; nunca como argumentos de línea de comandos. Los resúmenes, errores, diagnósticos, registros y resultados de MCP no muestran valores ni identificadores internos de los secretos. El modo `--json` tampoco expone rutas de la base ni tokens de importación, y no convierte a un agente en un canal seguro para introducir credenciales.

Al guardar o rotar una credencial se activa un valor nuevo e inmutable solo si aún coincide la revisión de la cuenta. En Linux y Windows, la escritura, la activación, el cambio de revisión y el marcado del valor anterior se confirman juntos en SQLite. En macOS, primero se escribe en el llavero y después se activa mediante una operación condicional; si falla, se intenta borrar el valor provisional del llavero. La credencial anterior solo se borra después de activar la nueva. Una limpieza pendiente permanece como `CLEANUP_REQUIRED` y se puede detectar con `config doctor` y procesar con `config cleanup-credentials`. Este último comprueba hasta 100 registros por ejecución y nunca elimina una credencial activa.

Para retirar una credencial, desactiva primero la cuenta. El servidor desvincula la credencial antes de intentar borrarla. Quitar una cuenta de forma lógica conserva su identidad operativa y su nombre reservado; desactiva el acceso al proveedor, marca las credenciales para limpieza y solo intenta un número acotado de eliminaciones. Un fallo al borrar no reactiva la cuenta ni su credencial.

La selección del modo y del catálogo se guarda en un archivo auxiliar privado junto al TOML (`config.bootstrap.toml` para `config.toml`). El archivo, su directorio inmediato, la base, sus archivos WAL/SHM y los bloqueos se comprueban por tipo, propiedad, permisos e identidad. Se actualiza solo el archivo auxiliar mediante un reemplazo atómico condicionado a su revisión; `db_location` sigue identificando el índice del modo de compatibilidad, no `managed_db_location`. En POSIX se verifica el propietario actual, se usan directorios `0700` y archivos `0600`, se recorren los componentes sin seguir enlaces y con descriptores de directorio, se exigen archivos con un solo enlace y se usan bloqueos `fcntl` con espera limitada.

Antes de [actualizar catálogos gestionados v3–v10 a v11](/es/configuration/#upgrading-a-managed-catalog-to-v9), detén todos los procesos que usen el catálogo y conserva una copia privada y coherente. La migración comprueba el esquema y los archivos privados, aplica los cambios en una transacción y registra la versión al final. No lee ni copia secretos; una migración fallida conserva la versión de origen. Se conserva la configuración de copias en Enviados. Las versiones anteriores no pueden abrir v11.

### Requisitos del sistema de archivos en Windows {#windows-filesystem-boundary}

El catálogo y su archivo auxiliar, las descargas de adjuntos y los resultados temporales grandes requieren una ruta normal con letra de unidad en un volumen NTFS fijo y local, con al menos un directorio validado por debajo de la raíz. No se admiten destinos directamente en la raíz (`C:\archivo`), rutas UNC, unidades de red o remotas, espacios de nombres de dispositivos (`\\?\` y `\\.\`), flujos de datos alternativos, FAT/exFAT ni sistemas de archivos desconocidos. Se rechazan antes de crear directorios, abrir SQLite, consultar al proveedor o manipular credenciales.

El servidor mantiene abiertos los componentes durante las comprobaciones, sin seguir puntos de reanálisis ni permitir su eliminación mientras se validan. Rechaza enlaces simbólicos, uniones de directorio, puntos de montaje y otros puntos de reanálisis. Comprueba el número de serie del volumen y el identificador del archivo en el descriptor abierto, y exige archivos regulares con un solo enlace. Los objetos privados pertenecen al usuario actual y usan una DACL protegida que solo concede acceso a ese usuario, `LocalSystem` y el grupo integrado de administradores. Las entradas OWNER RIGHTS/CREATOR OWNER corresponden al propietario ya validado. Se rechazan propietarios ajenos, DACL desconocidas o nulas y permisos concedidos a otros SID. Solo una creación explícita puede normalizar una DACL de un directorio existente que ya sea seguro; la validación nunca repara un directorio inseguro.

Los bloqueos entre procesos usan `LockFileEx` con espera acotada. La base, WAL, SHM y archivos de bloqueo se validan antes de abrir SQLite y después de preparar WAL; en Windows, los auxiliares se comprueban bajo el bloqueo de inicialización. Los reemplazos escriben y vacían un archivo privado en el mismo directorio, lo sustituyen de forma atómica en el mismo volumen y verifican la identidad y el tamaño finales. Si la operación no autoriza sobrescribir y otro proceso crea el destino primero, se conserva ese destino. Si el fallo ocurre antes del reemplazo, se conserva el archivo anterior. No hay alternativa que copie y borre entre volúmenes ni que reduzca las comprobaciones a la ruta.

### Seguridad al importar ajustes anteriores {#legacy-import-security}

`config import-legacy` muestra una vista previa de la configuración efectiva de TOML y del entorno. Incluye ajustes de conexión y de política que no son secretos, el tipo de origen de las credenciales y las revisiones de destino. La vista previa no lee secretos ni escribe en el catálogo; la presencia de contraseñas de entorno se detecta por el nombre de la variable. Los valores se leen solo en la aplicación confirmada del plan. En la interfaz se requiere marcar la casilla de revisión; el token de vista previa es de un solo uso, caduca a los diez minutos y está ligado al catálogo y a la revisión de la selección.

Al aplicar, el servidor comprueba colisiones de nombres, capacidad y conflictos antes de resolver secretos; vuelve a validar el origen, la selección y las revisiones antes de cada lectura o escritura sensible. Antes del cambio de modo compara también las credenciales de las cuentas sin cambios: si difieren, no sobrescribe ninguna y bloquea el cambio. La activación final vuelve a verificar las revisiones y los valores bajo bloqueo. Errores, cambios concurrentes, limpiezas pendientes o tipos de cuenta no admitidos mantienen seleccionado el modo de compatibilidad. La importación no reescribe ni elimina el TOML, las variables de entorno ni las entradas del llavero anterior.

## Cabeceras de autenticación observadas {#observed-authentication-headers}

`get_emails_content` devuelve por defecto `Authentication-Results`, `Received` y `Reply-To` tal como están almacenadas. Pueden revelar IP o nombres internos; usa `include_headers=[]` para omitirlas. Confía en los resultados de autenticación solo si vienen de una pasarela receptora de confianza que elimine las cabeceras falsificadas que se atribuyan su identidad. Una comprobación de dominio satisfactoria no verifica a una persona, una factura ni una orden de pago. Revisa las discrepancias entre `Reply-To` y el remitente mostrado; pueden ser legítimas. La falta de evidencia fiable no satisface una regla que exige autenticación.

## HTML original al leer mensajes {#original-html-in-content-reads}

Con `get_emails_content(include_html=true)`, el cliente recibe HTML decodificado no fiable. El servidor no lo sanea ni lo renderiza y no descarga los recursos a los que hace referencia. El cliente debe aplicar su propia política antes de mostrarlo o citarlo.

## Eventos de calendario extraídos de mensajes {#calendar-event-observations}

`get_emails_content` extrae eventos de partes MIME directas, no de mensajes adjuntos ni de adjuntos multiparte anidados. Los participantes, detalles y enlaces son datos no verificados. La extracción no valida al organizador ni la invitación, no responde, no importa el evento ni se une a reuniones. El servidor no abre ni valida los enlaces de reunión como destinos. Reenviar un mensaje no extrae eventos y sigue respetando la opción de incluir adjuntos.

## Archivos temporales para resultados grandes {#temporary-oversized-results}

Cuando un resultado válido de `get_emails_content` supera el límite de tamaño de la respuesta MCP, el servidor guarda el JSON en un directorio temporal privado con nombre aleatorio. Devuelve la ruta local exacta, el tamaño, el resumen SHA-256, el tipo de medio y un aviso sobre la duración del archivo. Las lecturas que caben en la respuesta y los comandos de gestión no dependen de ese directorio. Si la plataforma no permite crearlo con los controles requeridos, fallan solo los resultados que necesitan ese archivo. Los objetos se crean en exclusiva, sin seguir enlaces y con verificaciones de identidad, tipo, permisos, número de enlaces y tamaño. En Windows se usa NTFS local fijo con una DACL protegida.

Esos archivos contienen correo privado. El servidor no los guarda en SQLite ni en la configuración y los elimina al cerrarse normalmente. Una terminación abrupta puede dejar restos; las limpiezas posteriores solo retiran objetos antiguos cuya identidad y permisos puedan verificarse. En Windows, un bloqueo `LockFileEx` impide que la antigüedad de un directorio lo haga apto para la limpieza mientras siga activo el proceso propietario. No hay URL remota, ruta HTTP, listado ni lector MCP de archivos arbitrarios. Conecta un cliente local solo si sus propias herramientas de archivos están autorizadas a leer las rutas que devuelve el servidor.

## Etiquetas semánticas y contenido de adjuntos {#semantic-tags-and-embedded-attachments}

Los nombres de etiquetas y sus palabras clave pueden revelar cómo organizas el correo. Se guardan en la configuración privada de la cuenta. Solo se modifican etiquetas semánticas con `writable=true`; quedan intactas las banderas estándar, las etiquetas de solo lectura y las palabras clave ajenas a la asignación.

`get_attachment_content` devuelve por MCP los bytes decodificados originales sin escribir en disco. Requiere `enable_attachment_content=true`, vuelve a comprobar la autorización después de recuperar el adjunto y respeta el límite global de tamaño del resultado serializado. Activar `download_attachment` no activa esta transferencia. Habilítala solo para un cliente de confianza que necesite esos bytes, por ejemplo uno remoto que no puede leer rutas del servidor.

## Privacidad del índice de metadatos {#indexed-metadata-privacy}

La proyección SQLite no incluye cuerpos de mensajes, MIME sin procesar, adjuntos, contraseñas, tokens ni referencias internas a secretos. Sí puede contener nombres de buzones, UID, UIDVALIDITY, banderas, huellas del origen de la cuenta, identificadores de mensaje, asuntos, remitentes, destinatarios y fechas. Las huellas del origen de las cuentas en modo de compatibilidad son hashes unidireccionales de datos no secretos de identidad y del servidor de entrada. La base del índice y sus archivos auxiliares tienen controles de propiedad y protección contra enlaces; se comprueba el esquema de aplicación antes de activar WAL. Borrar el índice no borra el correo en el proveedor, pero una copia del índice revela metadatos de las comunicaciones.

## Almacenamiento de credenciales en modo de compatibilidad {#credential-storage}

En modo `legacy`, `credential_storage` controla dónde se guardan las credenciales persistidas por la aplicación. El archivo de configuración predeterminado es `~/.config/mcp-email-server/config.toml`.

### `auto` {#auto}

Es el valor predeterminado en modo de compatibilidad. Comprueba que puede guardar y leer un valor de prueba en el llavero activo. Si no hay un llavero utilizable, como ocurre en muchas sesiones sin escritorio o contenedores, advierte y guarda los secretos en TOML. El resultado se conserva mientras el proceso esté activo; reinicia si desbloqueas o reparas el llavero.

### `keyring` {#keyring}

Exige un llavero utilizable. Si falla una escritura, devuelve un error en vez de guardar la credencial en texto claro.

### `plaintext` {#plaintext}

Guarda las credenciales directamente en TOML y no usa el llavero en operaciones ordinarias. En POSIX, los nuevos directorios inmediatos se crean con `0700` y el archivo se escribe de forma atómica con `0600`; no se cambian en silencio los permisos de directorios existentes. No presupongas que un directorio anterior o una copia está protegido: comprueba los permisos con los controles del sistema operativo o del contenedor.

### Representación en el llavero {#keyring-representation}

Cuando se usa el llavero, TOML guarda el marcador reservado `__KEYRING__`, no el secreto. El servicio es `mcp-email-server` y la entrada tiene el formato `<cuenta>:<incoming|outgoing|api_key>`. El marcador no puede usarse como contraseña.

### Credenciales suministradas por el entorno {#environment-provided-secrets}

`credential_storage` no protege ni traslada contraseñas que estén en el JSON de un cliente MCP, el entorno del proceso, CI o los metadatos de un contenedor. Usa los mecanismos de inyección de secretos de la plataforma. Si debes guardar un valor literal, restringe el archivo al usuario que ejecuta el cliente y exclúyelo del control de versiones y de los diagnósticos. En Docker, inyecta los secretos solo al ejecutar el contenedor, no mediante argumentos de compilación ni capas de imagen. Las herramientas MCP y los formularios ordinarios no leen los secretos de cuentas configuradas mediante el entorno en modo de compatibilidad; usa la importación explícita y revisada.

## Migración de credenciales {#credential-migration}

`mcp-email-server migrate-credentials --to keyring` y `mcp-email-server migrate-credentials --to plaintext` solo migran credenciales del TOML persistido, sin aplicar los ajustes de entorno. Si `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE` contradice el destino, las ejecuciones futuras seguirán obedeciendo esa variable. Al migrar a texto claro, el comando intenta borrar las entradas referenciadas en el llavero e indica las que siguen ahí o no pudo comprobar. En modo gestionado estos comandos se rechazan; usa `account set-secret` desde tu terminal.

### Limitaciones del llavero {#keyring-limitations}

#### Acceso al llavero de macOS por ejecutable {#application-specific-keychain-access}

El llavero de macOS puede asociar permisos a la ruta del ejecutable. `uvx` puede resolver una ruta nueva y provocar una solicitud de permiso o una denegación. Elige el permiso persistente correspondiente o instala el ejecutable en una ruta estable.

#### Confianza en el servicio de llavero {#backend-trust}

La prueba de `auto` solo comprueba que el llavero puede escribir y leer un valor. Si instalaste un servicio de llavero de terceros, comprueba cómo protege los datos.

#### Operaciones no transaccionales {#non-transactional-backends}

En modo de compatibilidad, la escritura en el llavero y el reemplazo del TOML son operaciones separadas. Una interrupción puede dejar entradas huérfanas o marcadores sin un secreto asociado. Mantén una copia privada y verifica los avisos sobre fallos de limpieza.

## Lista de destinatarios permitidos {#recipient-allowlist}

Una lista vacía bloquea `send_email`, `forward_email` y `save_to_mailbox`, incluso si SMTP está configurado y la cuenta tiene permiso `send`. El rechazo se produce antes de acceder al proveedor, incluida la lectura del mensaje que se quiere reenviar. `list_allowed_recipients` devuelve una lista vacía cuando no se puede enviar. No es un modo de solo lectura: los otros permisos de modificación siguen vigentes.

En la interfaz, ve a **Ajustes → Acceso y seguridad → Destinatarios permitidos**. En modo de compatibilidad puedes configurar `allowed_recipients` en TOML o usar `MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS` con elementos separados por comas. Se aceptan direcciones exactas y patrones glob con `*`, `?` o rangos como `[0-9]`. Se compara la dirección completa extraída, sin distinguir mayúsculas de minúsculas y sin usar el nombre visible. Deben coincidir todas las direcciones de Para, CC y CCO. `*@example.com` admite ese dominio, no un dominio cuyo nombre solo empiece igual. `*` (o `*@*`) permite cualquier destinatario válido para los tres flujos, no solo para los borradores, y no omite la validación ni los demás permisos. Usa patrones más estrechos siempre que puedas.

### Permisos de modificación y cuentas de solo lectura {#mutation-grants-and-read-only-accounts}

`allowed_mutations` se aplica de forma independiente de las listas, las capacidades de la cuenta y las protecciones de adjuntos. Si se omite el ajuste global, se conservan las cinco clases: `draft`, `organize`, `delete`, `send` y `append`. Una cuenta sin ajuste propio o con un valor nulo hereda la lista global; una lista explícita la sustituye. Usa `[]` para restringir la cuenta a solo lectura, sin marcado implícito como leído. Las herramientas siguen apareciendo en el catálogo MCP estático. Consulta la [configuración de permisos](/es/configuration/#mail-mutation-permissions) y su [efecto en cada herramienta](/es/tools/#mail-mutation-permissions).

`save_draft` sin destinatarios es válido aunque la lista esté vacía, siempre que se conceda `draft`. Si indicas destinatarios, cada uno debe estar permitido antes de leer adjuntos o guardar el mensaje. La excepción no abarca SMTP ni `save_to_mailbox`. El permiso `draft` solo autoriza `save_draft` en el buzón de borradores configurado o en el que tenga el atributo especial de Borradores si es único; la herramienta fija `\Draft` y no permite elegir buzón o banderas. No se inventan ni se crean buzones de forma implícita. Para crearlos, usa `create_mailbox` con `organize`, que no permite expurgar mensajes marcados para borrado que no formen parte de la operación.

La revisión de un borrador identifica la cuenta, la carpeta y la versión del mensaje; no concede permisos. `update_draft` requiere `draft` y `delete`; `send_draft` requiere `send` y `delete`. Si la entrega SMTP es parcial o incierta, se conserva el borrador. Comprueba el resultado antes de reintentar.

Los permisos y la autorización de la cuenta se vuelven a comprobar antes de cada efecto independiente. `send` solo permite guardar en Enviados la copia del mensaje cuya entrega aceptó SMTP, no ejecutar `APPEND` de forma general. Revocar `send` después de la aceptación puede impedir esa copia, pero no anula la entrega ni provoca que se vuelva a enviar. Reenviar requiere `send`. Tras la aceptación por SMTP, marcar el mensaje original con la palabra clave estándar de IMAP `$Forwarded` requiere además `organize`; sin ese permiso se omite la marca. La marca es independiente de las asignaciones `imap_keywords` de `set_email_tags`. En un buzón compartido, otras personas pueden ver que el mensaje se reenvió.

### Cambio de política al actualizar {#recipient-policy-upgrade-note}

Las versiones anteriores que interpretaban la lista vacía como acceso sin restricciones permitían envíos por error. Antes de actualizar un flujo que dependía de eso, indica explícitamente las direcciones o patrones previstos. Revisa también los valores con sintaxis glob, que ahora se interpretan como patrones. El cambio se aplica a ambos modos. Consulta los [errores de la lista de destinatarios](/es/troubleshooting/#recipient-allowlist-errors).

## Lista de remitentes entrantes permitidos {#sender-allowlist}

Configura direcciones o patrones glob con **Remitentes permitidos** en la interfaz, o con `allowed_senders` en TOML o `MCP_EMAIL_SERVER_ALLOWED_SENDERS` en el entorno en modo de compatibilidad. A diferencia de la lista de destinatarios, una lista de remitentes vacía no restringe la lectura. `list_allowed_senders` devuelve una lista vacía en ese caso.

Si el filtro está activo, se compara sin distinguir mayúsculas de minúsculas la única dirección de la cabecera `From`. Se bloquean las cabeceras vacías, mal formadas o con más de una dirección. Se filtran los listados, lecturas, adjuntos, mensajes de origen de reenvíos y operaciones de borrado, banderas, movimiento y archivado. No se recupera ni se marca como leído un mensaje bloqueado. Al reenviar se comprueba de nuevo la política antes de SMTP; un mensaje bloqueado se trata como si no existiera. Por defecto, los identificadores bloqueados en operaciones de modificación devuelven éxito sin cambios para no revelar si existen. `report_blocked_mutations = true` los indica como fallos, pero revela que el mensaje existe.

Este filtro no autentica al remitente: una cabecera `From` falsificada puede coincidir. Sigue usando los controles SPF, DKIM, DMARC y antispam de tu proveedor.

## Seguridad al repetir operaciones {#mutation-replay-safety}

Una conexión IMAP o SMTP puede fallar después de que el proveedor acepte una operación y antes de que llegue la respuesta. El resultado de los elementos afectados es `unknown`; no se reintentan automáticamente ni se tratan como fallos confirmados. Antes de repetir un envío, un `APPEND`, un movimiento, una eliminación o un cambio de banderas, revisa el buzón o la evidencia de entrega. Si el proveedor aplicó el cambio pero el índice no pudo actualizarse, se conserva el resultado del proveedor y se añade un aviso de conciliación, sin afirmar que se haya revertido la operación.

El borrado selectivo y el movimiento alternativo mediante copia y borrado requieren `UIDPLUS` y usan `UID EXPUNGE` solo sobre los mensajes elegidos. No usan `EXPUNGE` para todo el buzón, que podría confirmar borrados pendientes de otro cliente. `set_email_flags` rechaza `\Deleted`, `\Recent` y las palabras clave del proveedor.

## Correo descifrado y confianza en el cliente {#decrypted-mail-and-client-trust}

El [descifrado local de PGP/MIME](/es/configuration/#local-pgpmime-decryption) está desactivado por defecto. Actívalo solo para un cliente MCP local de confianza que use `stdio`: este puede ver el correo y los adjuntos descifrados y enviarlos a un servicio de modelos. Usa las claves y el agente GnuPG existentes, sin pedir frases de paso ni iniciar `pinentry`. Se comprueba la integridad del contenido descifrado, no la identidad del remitente ni una firma separada. Los filtros y los datos para conservar el hilo siguen basándose en el mensaje original que contiene la parte cifrada.

En mensajes OpenPGP/MIME reconocidos no se devuelve `html_body`. Los eventos de calendario descifrados tienen `meeting_urls` vacío, aunque otros campos de texto pueden contener enlaces. El servidor no indexa, registra ni vuelca automáticamente el contenido descifrado en archivos temporales. Una descarga solicitada de forma explícita sí puede guardar un adjunto en texto claro a través de los controles de descarga habituales. Las consultas de metadatos, las lecturas HTTP y los reenvíos no usan contenido descifrado. No cites material descifrado en una respuesta sin cifrar salvo que quieras divulgarlo.

## Acceso a adjuntos {#attachment-access}

Las descargas están desactivadas por defecto porque escriben datos de un correo en el disco del servidor. Se habilitan con `enable_attachment_download = true` en los ajustes o `MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD=true` en modo de compatibilidad. Son independientes de la transferencia de bytes por MCP.

Si omites `save_path`, el servidor usa una subcarpeta privada `mcp-email-server` en Descargas y sanea y acota el nombre del archivo antes de añadirle un sufijo aleatorio. En Windows usa la ubicación reconocida de Descargas del usuario o `~/Downloads`; si la carpeta está redirigida, solo se acepta una ubicación que cumpla los requisitos de NTFS local fijo. En otras plataformas usa `~/Downloads`. No recurre al directorio de trabajo ni modifica los permisos de la carpeta general de Descargas.

Puedes indicar un `save_path` exacto; se recomienda una ruta absoluta. Las rutas relativas se resuelven desde el directorio de trabajo del proceso servidor, no desde el cliente, y no se reescriben. Se comprueba el destino antes de resolver credenciales, conectar con el proveedor, recuperar el correo o decodificar el MIME. El límite es de 50 MiB para el mensaje sin procesar y 25 MiB para el adjunto decodificado. Un archivo regular privado que ya esté en la ruta exacta puede reemplazarse.

En POSIX se recorren los directorios sin seguir enlaces, mediante descriptores abiertos. Se rechazan propietarios inseguros y directorios modificables por terceros sin bit sticky; el destino existente debe ser un archivo regular privado de un solo enlace. El servidor escribe un archivo hermano temporal `0600`, sincroniza su contenido con `fsync`, lo reemplaza de forma atómica y comprueba la identidad y el tamaño finales. En Windows se aplica el [límite de NTFS local fijo](/es/security/#windows-filesystem-boundary), se rechazan puntos de reanálisis y destinos con enlaces duros o permisos demasiado amplios, y el reemplazo se realiza dentro del mismo volumen con confirmación de escritura en disco. Se conservan los archivos anteriores si se produce un fallo antes del reemplazo. La limpieza posterior de archivos temporales se limita a objetos antiguos que aún pasen las comprobaciones. No hay ninguna alternativa con validaciones más débiles.

Estos controles impiden que un nombre procedente del correo o un enlace, una unión de directorio o un archivo especial desvíen la escritura. No impiden que un cliente autorizado elija otras rutas expresas a las que tenga acceso el proceso. Limita los permisos de escritura del servidor y no des por seguro abrir o ejecutar un adjunto.

### Adjuntar archivos de este servidor {#local-attachment-sources}

Los catálogos gestionados nuevos bloquean los adjuntos de archivos locales. En **Configuración → Acceso y seguridad → Adjuntar archivos de este servidor**, elige **Solo directorios autorizados** y añade una carpeta específica.

Los catálogos actualizados y el modo heredado sin una política explícita conservan el acceso sin lista de directorios. Cada cuenta solo puede restringir la política global. Con un único directorio permitido, las rutas relativas parten de él; con varios, deben ser absolutas. Sin restricciones de directorio, parten del directorio de trabajo del servidor.

El servidor comprueba los permisos y los destinatarios antes de acceder al archivo. Solo lee archivos normales con un único enlace y no sigue enlaces simbólicos ni puntos de unión. Windows requiere un volumen NTFS fijo local. El correo reenviado y las partes MIME ya guardadas se conservan.

[Adjuntar archivos de este servidor](/configuration/#local-attachment-sources)

## Verificación de certificados TLS {#tls-certificate-verification}

Mantén `verify_ssl = true` en los servicios IMAP y SMTP remotos. Sin verificación, un tercero podría interceptar la conexión y las credenciales. Si `use_ssl` y `start_ssl` son ambos `false`, no hay TLS y `verify_ssl` no tiene efecto: el correo y las credenciales pueden viajar en texto claro. Reserva ese modo para un puente local de confianza, un túnel cifrado o una red aislada. Para servicios remotos, usa TLS implícito o STARTTLS.

Un puente de confianza que solo escucha en la interfaz local y usa un certificado autofirmado puede requerir una excepción como la siguiente:

```toml
[emails.incoming]
use_ssl = false
start_ssl = true
verify_ssl = false
```

Limita la excepción a esa conexión local concreta y mantén el modo TLS indicado por el puente. Consulta [Proton Mail Bridge](/es/providers/#proton-mail-bridge).

## Seguridad de los transportes HTTP {#http-transport-security}

SSE y Streamable HTTP validan por defecto `Host` y `Origin` para reducir el riesgo de DNS rebinding. Antes de exponer un transporte en la red, establece controles de autenticación y autorización, terminación TLS y una política de cortafuegos. Esto no habilita el acceso remoto a la interfaz de gestión. Consulta las [restricciones de host y origen](/es/transports/#dns-rebinding-protection).

## Direcciones autorizadas como remitente de salida {#outbound-sender-authority}

Por defecto se envía con la dirección principal. En la interfaz gestionada, abre **Direcciones de envío** en los detalles de la cuenta. También puedes configurar `allowed_from_addresses` mediante la CLI gestionada o en los ajustes de la cuenta en modo de compatibilidad. Las herramientas que redactan mensajes no pueden añadir alias. Limita los patrones a las identidades que controles: `*@example.com` autoriza todos los buzones de ese dominio. Se vuelve a comprobar la dirección resuelta y el nombre visible antes de SMTP `DATA` y de IMAP `APPEND`, incluida la copia independiente en Enviados. Revocar una identidad después de la aceptación SMTP puede impedir esa copia, pero no retirar el mensaje entregado. El acceso directo al protocolo es una autorización separada y más amplia.
