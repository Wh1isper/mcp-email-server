---
title: "Proveedores de correo"
description: "Consulta los servidores IMAP y SMTP, los puertos, el modo TLS y las credenciales para Gmail, iCloud, Fastmail, Proton Mail Bridge y otros proveedores."
---

Obtén la credencial IMAP de tu proveedor y abre `mcp-email-server ui`. Ve a **Cuentas → Añadir cuenta** y selecciona tu proveedor o escribe tu dirección para que la interfaz reconozca el dominio. Si usas un dominio de empresa, selecciona el proveedor de forma explícita para aplicar sus ajustes. Abre la **Guía de configuración** e introduce la credencial en **Contraseña o contraseña de aplicación**: según el proveedor, puede ser una contraseña, un código de autorización o una contraseña específica para clientes de correo.

Revisa el **Servidor de entrada**. Si quieres enviar correo, abre **Correo saliente (SMTP)**, marca **Activar envío** y añade al menos una dirección en **Ajustes → Acceso y seguridad → Destinatarios permitidos**. Introduce las credenciales solo en la interfaz local o cuando las solicite la CLI en tu terminal. No compartas credenciales ni enlaces de un solo uso en el chat ni a través de MCP.

En las tablas, **TLS** cifra la conexión desde el inicio (algunos proveedores lo llaman SSL/TLS). **STARTTLS** activa el cifrado TLS en una conexión ya abierta. Mantén activada la opción **Verificar el certificado del servidor** en servidores públicos. Para dominios personalizados, usa los nombres que publica tu proveedor; no des por hecho que sean `imap.<dominio>` y `smtp.<dominio>`.

Después de guardar, ejecuta `mcp-email-server account test <cuenta> incoming`, sustituyendo `<cuenta>` por el nombre de la cuenta en la aplicación. Si configuraste SMTP, ejecuta también la prueba `outgoing`: comprueba la autenticación sin enviar un mensaje. Luego pide al cliente MCP que enumere los mensajes recientes. Si falla la conexión, consulta [cómo verificarla](/es/getting-started/#verify-the-connection) y la [guía de resolución de problemas](/es/troubleshooting/).

**Copias de mensajes enviados.** Con el mismo usuario en los servidores siguientes, **Predeterminado** evita una copia IMAP adicional salvo que indiques una carpeta. **Guardar siempre** conserva los destinatarios Cco (Bcc) que el proveedor podría omitir. **No** evita la copia de la aplicación incluso con una carpeta personalizada.

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

Los ajustes del proveedor varían. `account test work outgoing` no envía `DATA` ni comprueba el archivado.

## Gmail {#gmail}

**Requisitos y credencial.** Activa la verificación en dos pasos en tu cuenta de Google y genera una [contraseña de aplicación](https://support.google.com/accounts/answer/185833) con el nombre `mcp-email-server`. En cuentas personales no hay que activar IMAP por separado. En Google Workspace, consulta con tu administrador si no puedes generar la contraseña: este método no funciona si la organización exige OAuth.

| Servicio | Servidor         | Puerto y seguridad     | Usuario                                 |
| -------- | ---------------- | ---------------------- | --------------------------------------- |
| IMAP     | `imap.gmail.com` | 993 TLS                | Dirección completa de Gmail o Workspace |
| SMTP     | `smtp.gmail.com` | 465 TLS o 587 STARTTLS | Dirección completa de Gmail o Workspace |

Selecciona **Gmail** también si tu dirección de Workspace usa un dominio propio. Consulta la [guía de IMAP y SMTP para Gmail](/es/providers/gmail-imap/) para ver los pasos de configuración y las alternativas cuando se exige OAuth.

## iCloud {#icloud}

Esta integración conecta con iCloud Mail directamente desde Windows, macOS o Linux. No necesita `Mail.app` ni AppleScript, a diferencia de las integraciones que controlan Apple Mail. Puedes configurar permisos por cuenta y limitar los destinatarios.

**Requisitos y credencial.** Necesitas iCloud Mail y autenticación de doble factor en tu cuenta de Apple. En **Inicio de sesión y seguridad → Contraseñas específicas para apps**, [genera una contraseña](https://support.apple.com/es-es/102654) y úsala en ambos servicios.

| Servicio | Servidor           | Puerto y seguridad | Usuario                                                                         |
| -------- | ------------------ | ------------------ | ------------------------------------------------------------------------------- |
| IMAP     | `imap.mail.me.com` | 993 TLS            | Normalmente la parte anterior a `@`; si falla, prueba con la dirección completa |
| SMTP     | `smtp.mail.me.com` | 587 STARTTLS       | Dirección completa de iCloud Mail                                               |

La dirección y el nombre de usuario son campos distintos. Consulta la [guía de iCloud Mail](/es/providers/icloud-mail/) para configurar un usuario distinto en cada servicio o hacerlo desde la CLI.

## Yahoo {#yahoo}

**Requisitos y credencial.** Necesitas una cuenta de Yahoo Mail que admita contraseñas de aplicación. En la configuración de seguridad de la cuenta, abre **Conexiones externas**, elige la opción para crear una contraseña de aplicación, asigna un nombre y genérala. Usa la misma contraseña en ambos servicios. Si necesitas revocarla, elimínala desde el mismo panel. Consulta [la ayuda de Yahoo](https://help.yahoo.com/kb/SLN15241.html) si la opción no aparece.

| Servicio | Servidor              | Puerto y seguridad | Usuario                     |
| -------- | --------------------- | ------------------ | --------------------------- |
| IMAP     | `imap.mail.yahoo.com` | 993 TLS            | Dirección completa de Yahoo |
| SMTP     | `smtp.mail.yahoo.com` | 465 TLS            | Dirección completa de Yahoo |

Si también usas Gmail o iCloud, añade Yahoo como cuenta independiente y selecciónala por su nombre al usar las herramientas MCP.

## Fastmail {#fastmail}

**Requisitos y credencial.** Necesitas un plan de Fastmail que incluya IMAP y SMTP; los planes Basic no los incluyen. En **Settings → Privacy & Security**, crea una contraseña de aplicación con acceso a **Mail** y úsala en ambos servicios. Para iniciar sesión, usa la dirección principal de acceso a Fastmail, no un alias de envío.

| Servicio | Servidor            | Puerto y seguridad     | Usuario                                |
| -------- | ------------------- | ---------------------- | -------------------------------------- |
| IMAP     | `imap.fastmail.com` | 993 TLS                | Dirección completa de inicio de sesión |
| SMTP     | `smtp.fastmail.com` | 465 TLS o 587 STARTTLS | Dirección completa de inicio de sesión |

Consulta la [guía de Fastmail](/es/providers/fastmail/) para comprobar qué planes son compatibles y cómo configurar alias. Si también tienes un servidor MCP específico de Fastmail, selecciona de forma explícita cuál debe usar el cliente.

## Zoho {#zoho}

**Requisitos y credencial.** El plan y la organización deben permitir IMAP. En Zoho Mail, abre **Mail Accounts** y activa el acceso IMAP. Si usas autenticación de doble factor o inicio de sesión federado, genera una contraseña en **Zoho Accounts → Security → App Passwords**.

| Servicio | Cuenta personal (EE. UU.) | Organización de pago con dominio propio (EE. UU.) | Puerto y seguridad     |
| -------- | ------------------------- | ------------------------------------------------- | ---------------------- |
| IMAP     | `imap.zoho.com`           | `imappro.zoho.com`                                | 993 TLS                |
| SMTP     | `smtp.zoho.com`           | `smtppro.zoho.com`                                | 465 TLS o 587 STARTTLS |

Usa tu dirección completa de Zoho en ambos servicios. Copia los nombres de servidor que muestra tu cuenta: dependen de la región y del tipo de cuenta. Consulta también los [ajustes IMAP y SMTP de Zoho](https://www.zoho.com/mail/help/imap-access.html).

## Proton Mail Bridge {#proton-mail-bridge}

**Requisitos y credencial.** Necesitas un [plan de Proton Mail que incluya Bridge](https://proton.me/mail/bridge). Ejecuta Bridge y el proceso MCP en el mismo entorno: el `127.0.0.1` del equipo no es el mismo que el de un contenedor. Instala Bridge, inicia sesión, selecciona la dirección y abre **Mailbox details**. Copia el usuario, los puertos y el modo de conexión que aparecen ahí. Usa la contraseña de Bridge, no la de Proton.

| Servicio | Servidor habitual | Puerto predeterminado | Seguridad y usuario                            |
| -------- | ----------------- | --------------------- | ---------------------------------------------- |
| IMAP     | `127.0.0.1`       | 1143                  | TLS o STARTTLS según Bridge; usuario de Bridge |
| SMTP     | `127.0.0.1`       | 1025                  | TLS o STARTTLS según Bridge; usuario de Bridge |

El perfil **Proton Bridge** propone STARTTLS en la conexión local. Usa los valores que muestra **Mailbox details** si difieren. Bridge utiliza un certificado autofirmado; si falla la validación, consulta la [excepción para conexiones locales de confianza](/es/security/#tls-certificate-verification) antes de cambiar la verificación. La [guía de Proton Mail Bridge](/es/providers/proton-mail-bridge/) explica cómo comprobar ambas conexiones.

## Outlook.com y Microsoft 365 {#outlook-microsoft-365}

Outlook.com, Hotmail, Live y Exchange Online exigen OAuth2 para IMAP. `mcp-email-server` inicia sesión en IMAP con contraseña y no puede conectarse directamente a estos buzones. Una contraseña de aplicación no sustituye a OAuth2. Activar SMTP AUTH en la organización tampoco restablece el acceso IMAP con contraseña.

| Buzón                           | IMAP                            | SMTP                                 | Usuario                      |
| ------------------------------- | ------------------------------- | ------------------------------------ | ---------------------------- |
| Outlook.com, Hotmail, Live      | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | Dirección completa del buzón |
| Microsoft 365 / Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | Dirección completa del buzón |

Los servidores de la tabla son los que publica Microsoft; no son una configuración compatible con el inicio de sesión IMAP de esta aplicación. Si tu organización dispone de otro servicio IMAP que admite contraseñas, pide sus datos al administrador, usa la [configuración manual](/es/providers/#custom-imap-smtp) y prueba esa conexión. Consulta la documentación de [Outlook.com](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com) y [Exchange Online](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online).

## QQ Mail {#qq-mail}

**Requisitos y credencial.** En el correo web de QQ, abre los ajustes de la cuenta, busca **POP3/IMAP/SMTP** o el acceso para clientes externos y activa IMAP/SMTP. Completa la verificación para generar un código de autorización (授权码) y úsalo como contraseña en ambos servicios.

| Servicio | Servidor      | Puerto y seguridad | Usuario                       |
| -------- | ------------- | ------------------ | ----------------------------- |
| IMAP     | `imap.qq.com` | 993 TLS            | Dirección completa de QQ Mail |
| SMTP     | `smtp.qq.com` | 465 TLS            | Dirección completa de QQ Mail |

Las búsquedas IMAP con caracteres no ASCII en `imap.qq.com` usan automáticamente UTF-8 entre comillas. Consulta la [guía de QQ Mail y NetEase](/es/providers/qq-netease-mail/) para configurar el acceso o los [problemas de búsqueda](/es/troubleshooting/#metadata-index-warnings-or-query_too_broad) si faltan resultados.

## NetEase 163, 126 y Yeah Mail {#netease}

**Requisitos y credencial.** En los ajustes del correo web, abre **POP3/SMTP/IMAP**, habilita IMAP/SMTP y genera un [código de autorización](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b). Úsalo como contraseña en ambos servicios e inicia sesión con tu dirección completa. El correo empresarial tiene sus propios ajustes.

| Dominio    | IMAP (993 TLS)  | SMTP (465 TLS)  |
| ---------- | --------------- | --------------- |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` |

Si el proveedor anuncia la extensión IMAP `ID`, el servidor envía una identificación mínima de forma automática. Si una búsqueda por asunto o por las cabeceras `From` o `To` no encuentra mensajes conocidos, consulta [la búsqueda local de cabeceras](/es/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search) y los [límites de `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`](/es/troubleshooting/#metadata-index-warnings-or-query_too_broad).

## Alibaba Mail (Aliyun) {#aliyun-mail}

**Requisitos y credencial.** El administrador debe habilitar el acceso de clientes externos. Revisa las opciones de seguridad y de clientes externos en el correo web. Si la organización exige una contraseña específica para el cliente, genérala allí y úsala en vez de la del correo web.

| Servicio | Servidor en China continental | Puerto y seguridad | Usuario                      |
| -------- | ----------------------------- | ------------------ | ---------------------------- |
| IMAP     | `imap.qiye.aliyun.com`        | 993 TLS            | Dirección completa del buzón |
| SMTP     | `smtp.qiye.aliyun.com`        | 465 TLS            | Dirección completa del buzón |

Selecciona **Alibaba Mail** para tu dominio de empresa. Si tu buzón está alojado en otra región, consulta la [tabla de servidores regionales de Alibaba](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information). A diferencia del [servicio MCP en la nube de Alibaba Mail](https://help.aliyun.com/en/document_detail/2925708.html), esta integración usa IMAP y SMTP y permite reunir Alibaba Mail y otros proveedores en un mismo catálogo local.
**Búsqueda en cabeceras.** En [#355](https://github.com/Wh1isper/mcp-email-server/issues/355), `imap.qiye.aliyun.com` devolvió `BAD` al aplicar filtros de cabecera con `SEARCH` de IMAP. Ese servidor e `imap.mxhichina.com`, [la dirección antigua documentada por Alibaba](https://help.aliyun.com/en/document_detail/36576.html), usan `local` de forma predeterminada para filtrar por asunto, remitente y destinatario. Los demás servidores mantienen `server`. Para cambiar este valor, configura `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` o el campo de cuenta heredado `imap_search_mode` con `server` o `local`.

## Tencent Exmail {#tencent-exmail}

**Requisitos y credencial.** El administrador debe permitir el acceso IMAP/SMTP de clientes externos. Activa ese servicio en los ajustes de envío y recepción del correo web. Si tu cuenta tiene activado el inicio de sesión seguro, genera una contraseña específica para clientes (客户端专用密码) en los ajustes de vinculación o seguridad de la cuenta. En caso contrario, usa la credencial que indique el administrador.

| Servicio | Servidor             | Puerto y seguridad | Usuario                                 |
| -------- | -------------------- | ------------------ | --------------------------------------- |
| IMAP     | `imap.exmail.qq.com` | 993 TLS            | Dirección completa del buzón de empresa |
| SMTP     | `smtp.exmail.qq.com` | 465 TLS            | Dirección completa del buzón de empresa |

Selecciona **Tencent Exmail** para un dominio de empresa; **QQ Mail** es un perfil distinto para cuentas personales. Consulta los [ajustes de correo empresarial de Tencent](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25).

## IMAP y SMTP personalizados {#custom-imap-smtp}

Puedes configurar servicios como Namecheap Private Email (`mail.privateemail.com`), Purelymail, Migadu, Hostinger o Titan Email, o un servidor propio como Stalwart o Dovecot con un servicio SMTP de envío. Obtén del proveedor o del administrador los servidores, puertos, modos TLS y credenciales de cada servicio. El proceso MCP debe poder acceder a un servidor IMAP que admita contraseñas y, si quieres enviar, a un servidor SMTP de envío. Los dos servicios pueden tener usuarios y credenciales distintos.

| Servicio | Servidor                                     | Combinaciones habituales | Usuario                                  |
| -------- | -------------------------------------------- | ------------------------ | ---------------------------------------- |
| IMAP     | Indicado por el proveedor o el administrador | 993 TLS o 143 STARTTLS   | Usuario IMAP facilitado por el proveedor |
| SMTP     | Indicado por el proveedor o el administrador | 465 TLS o 587 STARTTLS   | Usuario SMTP facilitado por el proveedor |

Comprueba que el nombre del servidor, el puerto, el modo de seguridad y el certificado sean los correctos. Si tienes problemas con Enviados o Borradores, consulta los nombres y atributos que devuelve `list_mailboxes` y la [guía para elegir un buzón de enviados](/es/guides/#save-messages-to-a-custom-sent-folder). Ejecuta la prueba `incoming` y, si configuraste SMTP, la prueba `outgoing`.

Para [Free Custom Domain Email](https://freecustomdomain.email/#setup), elige la
configuración personalizada de IMAP y SMTP. Abre **Mail apps** en Freemail,
crea una contraseña de aplicación y copia el nombre del servidor que aparece
allí. El valor predeterminado es `mail.freecustomdomain.email`. Usa la
dirección completa del buzón y esa contraseña con IMAP en el puerto 993 con TLS.
Si configuras el envío, usa los mismos datos para SMTP en el puerto 465 con
TLS o en el puerto 587 con STARTTLS.
