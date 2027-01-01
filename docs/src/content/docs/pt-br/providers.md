---
title: "Configurações IMAP e SMTP por provedor de e-mail"
description: "Encontre os servidores, as portas, os modos TLS e as credenciais exigidas por Gmail, iCloud, Proton Mail Bridge e outros provedores."
---

Obtenha uma credencial IMAP no seu provedor e abra **Contas → Adicionar conta** na interface local (`mcp-email-server ui`). Se você usa um domínio próprio, selecione o provedor para manter os servidores sugeridos. Use o **Guia de configuração** e informe a credencial em **Senha ou senha de app**. Esse campo também aceita o código de autorização ou a senha específica de cliente quando o provedor os exige. Confira o **Servidor de entrada** e ative **Envio de e-mails (SMTP)** somente se precisar enviar. Para isso, confira também a permissão de envio da conta e adicione um destinatário em **Configurações → Acesso e segurança**.

Nas tabelas, **TLS** significa que a conexão é criptografada desde o início (às vezes indicado como SSL/TLS). **STARTTLS** negocia TLS depois de abrir a conexão. Mantenha **Verificar o certificado do servidor** ativado em servidores públicos. Use os nomes de host publicados pelo provedor: `imap.<domínio>` e `smtp.<domínio>` não são garantidos.

Depois de salvar, execute `mcp-email-server account test <account> incoming`, substituindo `<account>` pelo apelido da conta. Se configurou SMTP, teste também com `outgoing`: esse comando autentica sem enviar mensagens. Em seguida, peça ao cliente MCP que liste as mensagens recentes. Se a autenticação ou o TLS falhar, consulte [Solução de problemas](/pt-br/troubleshooting/#imap-or-smtp-tls-fails). Informe as credenciais somente na interface local ou no prompt da CLI, nunca no chat ou via MCP.

**Cópias de mensagens enviadas.** Com o mesmo login nos servidores abaixo, **Padrão** evita uma cópia IMAP extra, exceto quando uma pasta é especificada. **Sempre salvar** preserva os destinatários Cco (Bcc) que o provedor pode omitir. **Desativado** impede a cópia do aplicativo mesmo com uma pasta personalizada.

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

As configurações do provedor variam. `account test work outgoing` não envia `DATA` e não verifica o arquivamento.

## Gmail {#gmail}

Ative a verificação em duas etapas na Conta do Google e [gere uma senha de app](https://support.google.com/accounts/answer/185833) com o nome `mcp-email-server`. O Gmail pessoal não exige ativar o IMAP separadamente. No Google Workspace, confirme com o administrador se o IMAP e senhas de app são permitidos. Uma política que exige OAuth não é compatível com esta configuração por senha.

| Serviço | Servidor         | Porta e segurança       | Nome de usuário                         |
| ------- | ---------------- | ----------------------- | --------------------------------------- |
| IMAP    | `imap.gmail.com` | 993 TLS                 | Endereço completo do Gmail ou Workspace |
| SMTP    | `smtp.gmail.com` | 465 TLS ou 587 STARTTLS | Endereço completo do Gmail ou Workspace |

Para um domínio próprio do Workspace, selecione **Gmail**. Consulte o [guia de IMAP e SMTP do Gmail](/pt-br/providers/gmail-imap/) para alternativas com OAuth e as [configurações IMAP](https://support.google.com/mail/answer/7126229) e [SMTP](https://support.google.com/a/answer/176600) do Google.

## iCloud Mail {#icloud}

Ative a autenticação de dois fatores da Conta Apple e [gere uma senha específica de app](https://support.apple.com/en-us/102654) em **Início de sessão e segurança → Senhas específicas de apps**. Use essa senha nos dois serviços. A conexão é direta: funciona em Windows, macOS e Linux e não depende do aplicativo Mail da Apple.

| Serviço | Servidor           | Porta e segurança | Nome de usuário                                                                   |
| ------- | ------------------ | ----------------- | --------------------------------------------------------------------------------- |
| IMAP    | `imap.mail.me.com` | 993 TLS           | Geralmente a parte antes de `@`; se necessário, use o endereço completo do iCloud |
| SMTP    | `smtp.mail.me.com` | 587 STARTTLS      | Endereço completo do iCloud Mail                                                  |

O endereço da conta e o nome de usuário são campos distintos. Veja as [configurações da Apple](https://support.apple.com/en-us/102525) e o [guia do iCloud Mail](/pt-br/providers/icloud-mail/) para usar logins diferentes no IMAP e no SMTP.

## Yahoo Mail {#yahoo}

Na página de segurança da Conta Yahoo, abra **Conexões externas** e gere uma senha de app. Use-a em ambos os serviços. Se a opção não aparecer, consulte as [instruções do Yahoo](https://help.yahoo.com/kb/SLN15241.html). Para revogar o acesso, exclua a senha de app nessa mesma página.

| Serviço | Servidor              | Porta e segurança | Nome de usuário            |
| ------- | --------------------- | ----------------- | -------------------------- |
| IMAP    | `imap.mail.yahoo.com` | 993 TLS           | Endereço completo do Yahoo |
| SMTP    | `smtp.mail.yahoo.com` | 465 TLS           | Endereço completo do Yahoo |

Adicione o Yahoo como uma conta separada e use o apelido dessa conta nas chamadas MCP. Veja também as [configurações de servidor do Yahoo](https://help.yahoo.com/kb/SLN4075.html).

## Fastmail {#fastmail}

Use um plano que inclua acesso IMAP e SMTP; o plano Basic não inclui esses protocolos. Em **Settings → Privacy & Security**, gere uma senha de app com acesso a **Mail** e use-a nos dois serviços. Informe o endereço com o qual você entra no Fastmail, não um alias de envio.

| Serviço | Servidor            | Porta e segurança       | Nome de usuário                        |
| ------- | ------------------- | ----------------------- | -------------------------------------- |
| IMAP    | `imap.fastmail.com` | 993 TLS                 | Endereço completo de login do Fastmail |
| SMTP    | `smtp.fastmail.com` | 465 TLS ou 587 STARTTLS | Endereço completo de login do Fastmail |

Consulte o [guia de conexão do Fastmail](/pt-br/providers/fastmail/) para conferir planos e aliases de envio, ou a [referência de servidores e portas](https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports) do provedor.

## Zoho Mail {#zoho}

O plano e a política da organização precisam permitir IMAP. No Zoho Mail, abra as configurações de contas da caixa de correio e habilite o IMAP. Se você usa autenticação de dois fatores ou acesso federado, gere uma senha de aplicativo em **Zoho Accounts → Security → App Passwords**.

| Serviço | Conta pessoal (EUA) | Organização paga com domínio próprio (EUA) | Porta e segurança       |
| ------- | ------------------- | ------------------------------------------ | ----------------------- |
| IMAP    | `imap.zoho.com`     | `imappro.zoho.com`                         | 993 TLS                 |
| SMTP    | `smtp.zoho.com`     | `smtppro.zoho.com`                         | 465 TLS ou 587 STARTTLS |

Use o endereço completo da conta Zoho nos dois serviços. Confira os nomes de servidor exibidos na sua conta: eles variam conforme a região e o tipo de conta. Veja as [configurações do Zoho Mail](https://www.zoho.com/mail/help/imap-access.html).

## Proton Mail Bridge {#proton-mail-bridge}

Você precisa de um [plano com acesso ao Bridge](https://proton.me/mail/bridge). Execute o Bridge e o processo MCP no mesmo ambiente: o `127.0.0.1` do host não é o mesmo de dentro de um contêiner.

Instale o Bridge, entre na sua conta, selecione o endereço e abra **Mailbox details**. Copie o nome de usuário, a senha, as portas e o modo de conexão exibidos para esse endereço. A senha do Bridge é diferente da senha da conta Proton.

| Serviço | Servidor usual | Porta padrão | Segurança e nome de usuário                                  |
| ------- | -------------- | ------------ | ------------------------------------------------------------ |
| IMAP    | `127.0.0.1`    | 1143         | TLS ou STARTTLS conforme o Bridge; nome de usuário do Bridge |
| SMTP    | `127.0.0.1`    | 1025         | TLS ou STARTTLS conforme o Bridge; nome de usuário do Bridge |

A opção **Proton Bridge** sugere o padrão local STARTTLS. Use as [portas exibidas no Bridge](https://proton.me/support/port-already-occupied-error) e confira o modo de segurança. O Bridge usa um [certificado autoassinado](https://proton.me/support/bridge-ssl-connection-issue); se a validação falhar, consulte a [exceção para uma ponte local confiável](/pt-br/security/#tls-certificate-verification) antes de alterar a verificação de certificados. Veja o [guia do Bridge](/pt-br/providers/proton-mail-bridge/) para a configuração e os testes dos dois serviços.

## Outlook.com e Microsoft 365 {#outlook-microsoft-365}

O IMAP do Outlook.com, Hotmail, Live e Exchange Online exige OAuth2. O `mcp-email-server` autentica o IMAP com senha e não consegue se conectar diretamente a essas caixas, nem com senha de app. Ativar o SMTP AUTH no Microsoft 365 não volta a habilitar o IMAP por senha.

| Caixa de correio                | IMAP                            | SMTP                                 | Nome de usuário            |
| ------------------------------- | ------------------------------- | ------------------------------------ | -------------------------- |
| Outlook.com, Hotmail, Live      | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | Endereço completo da caixa |
| Microsoft 365 / Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | Endereço completo da caixa |

A tabela identifica os servidores; ela não torna o login por senha compatível. Se a organização oferece um serviço IMAP separado que aceita senha, solicite os dados ao administrador e use a [configuração manual](/pt-br/providers/#custom-imap-smtp). Só execute o teste de entrada com esse servidor alternativo. Veja as [configurações do Outlook.com](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com) e a [política de autenticação do Exchange Online](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online).

## QQ Mail {#qq-mail}

No webmail, abra **Settings → Accounts**, encontre **POP3/IMAP/SMTP** ou o acesso de aplicativos externos e habilite IMAP e SMTP. Conclua a verificação para gerar um código de autorização de cliente (授权码) e use-o nos campos de senha. Se necessário, consulte a [ajuda do QQ Mail](https://service.mail.qq.com/).

| Serviço | Servidor      | Porta e segurança | Nome de usuário              |
| ------- | ------------- | ----------------- | ---------------------------- |
| IMAP    | `imap.qq.com` | 993 TLS           | Endereço completo do QQ Mail |
| SMTP    | `smtp.qq.com` | 465 TLS           | Endereço completo do QQ Mail |

As buscas IMAP com caracteres não ASCII em `imap.qq.com` usam automaticamente UTF-8 entre aspas. Consulte o [guia de QQ Mail e NetEase](/pt-br/providers/qq-netease-mail/) ou a [solução de problemas de busca](/pt-br/troubleshooting/#metadata-index-warnings-or-query_too_broad).

## NetEase 163, 126 e Yeah Mail {#netease}

No webmail, abra **POP3/SMTP/IMAP**, habilite IMAP e SMTP e [gere um código de autorização de cliente](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b). Use o código como senha para os dois serviços. As contas corporativas têm configurações próprias.

| Domínio    | IMAP (993 TLS)  | SMTP (465 TLS)  | Nome de usuário              |
| ---------- | --------------- | --------------- | ---------------------------- |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | Endereço completo do NetEase |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | Endereço completo do NetEase |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | Endereço completo do NetEase |

O servidor envia um `ID` IMAP compacto quando o provedor anuncia suporte. Se a busca por assunto, remetente ou destinatário não encontrar mensagens conhecidas, consulte a [busca local por cabeçalhos](/pt-br/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search) e os [limites de `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`](/pt-br/troubleshooting/#metadata-index-warnings-or-query_too_broad). A NetEase mantém uma [tabela de servidores](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac22b85ac2e7c90cd63).

## Alibaba Mail (Aliyun) {#aliyun-mail}

O administrador deve permitir o acesso por aplicativos externos. Nas configurações de segurança do webmail, verifique se a organização exige uma senha de segurança específica para o cliente. Nesse caso, gere-a e use-a no lugar da senha do webmail.

| Serviço | Servidor na China continental | Porta e segurança | Nome de usuário            |
| ------- | ----------------------------- | ----------------- | -------------------------- |
| IMAP    | `imap.qiye.aliyun.com`        | 993 TLS           | Endereço completo da caixa |
| SMTP    | `smtp.qiye.aliyun.com`        | 465 TLS           | Endereço completo da caixa |

Selecione **Alibaba Mail** se a empresa usa domínio próprio. Consulte a [tabela de servidores regionais](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information) para caixas hospedadas em outras regiões. Com esta integração, o servidor MCP local se conecta diretamente por IMAP e SMTP, independentemente do [serviço MCP na nuvem da Alibaba](https://help.aliyun.com/en/document_detail/2925708.html).
**Busca por cabeçalhos.** Em [#355](https://github.com/Wh1isper/mcp-email-server/issues/355), `imap.qiye.aliyun.com` retornou `BAD` para `SEARCH` de IMAP com filtros de cabeçalho. Esse servidor e `imap.mxhichina.com`, [o endereço antigo documentado pela Alibaba](https://help.aliyun.com/en/document_detail/36576.html), usam `local` por padrão para filtros de assunto, remetente e destinatário. Os demais servidores mantêm `server`. Para substituir o padrão, defina `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` ou o campo legado de conta `imap_search_mode` como `server` ou `local`.

## Tencent Exmail {#tencent-exmail}

O administrador deve permitir IMAP e SMTP para clientes externos. Habilite os dois serviços nas configurações de envio e recebimento do webmail. Em contas com login seguro, gere uma senha específica para o cliente (客户端专用密码) nas configurações de segurança. Caso contrário, use a credencial indicada pelo administrador.

| Serviço | Servidor             | Porta e segurança | Nome de usuário                        |
| ------- | -------------------- | ----------------- | -------------------------------------- |
| IMAP    | `imap.exmail.qq.com` | 993 TLS           | Endereço completo da caixa corporativa |
| SMTP    | `smtp.exmail.qq.com` | 465 TLS           | Endereço completo da caixa corporativa |

Selecione **Tencent Exmail** para um domínio corporativo; a opção **QQ Mail** serve para contas pessoais. Veja as [configurações de clientes de e-mail corporativo da Tencent](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25).

## IMAP e SMTP personalizados {#custom-imap-smtp}

Use as configurações publicadas pelo provedor ou administrador. A opção manual funciona, por exemplo, com [Namecheap Private Email](https://www.namecheap.com/support/knowledgebase/article.aspx/1179/2175/general-private-email-configuration-for-mail-clients-and-mobile-devices/) (`mail.privateemail.com`), [Purelymail](https://purelymail.com/docs/setup/technical), [Migadu](https://www.migadu.com/guides/), [Hostinger ou Titan Email](https://www.hostinger.com/support/1583644-does-hostinger-support-pop3-imap-and-smtp/) e servidores próprios como Stalwart ou Dovecot com um serviço de submissão SMTP.

O processo MCP deve conseguir alcançar um servidor IMAP que aceite senha e, para enviar, um serviço SMTP de submissão. Peça ao administrador os dados de cada serviço; nomes de usuário e credenciais de entrada e saída podem ser diferentes.

| Serviço | Servidor                    | Combinações comuns      | Nome de usuário                   |
| ------- | --------------------------- | ----------------------- | --------------------------------- |
| IMAP    | Indicado pelo administrador | 993 TLS ou 143 STARTTLS | Login IMAP indicado pelo provedor |
| SMTP    | Indicado pelo administrador | 465 TLS ou 587 STARTTLS | Login SMTP indicado pelo provedor |

Confira o nome do servidor, a porta, o modo de segurança e o certificado. Se houver problemas com Enviados ou Rascunhos, confira os nomes e sinalizadores retornados por `list_mailboxes` e consulte o [guia de pastas](/pt-br/guides/#save-messages-to-a-custom-sent-folder). Teste `incoming` e, se houver SMTP configurado, `outgoing`.

Para [Free Custom Domain Email](https://freecustomdomain.email/#setup), escolha a
configuração personalizada de IMAP/SMTP. Em **Mail apps** no Freemail, crie uma
senha de aplicativo e copie o nome de servidor exibido. O padrão é
`mail.freecustomdomain.email`. Use o endereço completo da caixa e essa senha
no IMAP pela porta 993 com TLS. Se configurar o envio, use as mesmas
credenciais no SMTP pela porta 465 com TLS ou pela porta 587 com STARTTLS.
