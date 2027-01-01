---
title: "메일 서비스별 IMAP·SMTP 설정"
description: "Gmail, iCloud Mail, Fastmail, QQ Mail, NetEase 등에서 필요한 인증 정보와 IMAP·SMTP 서버 주소, 포트, TLS 방식을 확인하세요."
---

제공업체에서 IMAP 인증 정보를 준비한 뒤 `mcp-email-server ui`를 실행하고 **계정 → 계정 추가**를 선택하세요. 제공업체를 선택하거나 이메일 주소를 입력하면 알려진 도메인에 맞춰 설정값이 제안됩니다. 회사의 사용자 지정 주소라면 제공업체를 직접 선택하세요. **설정 가이드**에서 필요한 인증 정보를 확인한 뒤 **비밀번호 또는 앱 비밀번호**에 입력하세요. 제공업체가 별도 인증 코드나 클라이언트 비밀번호를 요구하는 경우 그 값을 사용하세요. **수신 서버**를 확인하고 발신이 필요할 때만 <strong>메일 발신(SMTP)</strong>을 켜세요. 발신에는 계정의 `send` 권한과 **설정 → 접근 및 보안**에서 허용된 수신자도 필요합니다.

아래 표에서 **TLS**는 연결을 시작할 때부터 암호화하는 방식으로, 제공업체에 따라 SSL/TLS로 표시됩니다. **STARTTLS**는 연결을 연 뒤 TLS로 전환합니다. 공개 메일 서버에서는 **서버 인증서 확인**을 켜 두세요. 사용자 지정 도메인에 `imap.<domain>`이나 `smtp.<domain>`을 임의로 붙이지 말고 제공업체가 안내한 주소를 사용하세요.

저장한 뒤 `<account>`를 계정 별칭으로 바꿔 `mcp-email-server account test <account> incoming`을 실행하세요. SMTP도 설정했다면 `outgoing`으로 테스트하세요. 인증은 수행하지만 메일을 보내지는 않습니다. 이후 MCP 클라이언트에서 최근 메시지를 조회하세요. 인증이나 TLS에 실패하면 [연결 문제 해결](/ko/troubleshooting/#managed-mode-does-not-start)을 참고하세요. 인증 정보는 로컬 UI나 CLI 입력 프롬프트에만 입력하세요.

**보낸 메일 사본.** 아래 서버에서 수신 및 발신 로그인 이름이 같으면 **기본값** 은 IMAP 사본을 추가하지 않습니다. 폴더를 지정하면 기본적으로 저장됩니다. **항상 저장** 은 제공업체 사본에서 빠질 수 있는 숨은 참조(Bcc)를 보존합니다. **꺼짐** 은 폴더를 지정해도 앱에서 사본을 저장하지 않습니다.

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

제공업체 설정은 다를 수 있습니다. `account test work outgoing`은 `DATA`를 보내지 않으므로 보관 여부를 확인할 수 없습니다.

## Gmail {#gmail}

Google 계정에서 2단계 인증을 설정하고 앱 비밀번호를 사용할 수 있어야 합니다. Google Workspace는 조직의 IMAP 및 인증 정책을 확인하세요. 개인 Gmail은 IMAP을 별도로 켤 필요가 없습니다.

Google 계정의 [앱 비밀번호](https://support.google.com/accounts/answer/185833)에서 앱 이름을 `mcp-email-server`로 지정하고 비밀번호를 생성하세요. 앱 비밀번호를 사용할 수 없다면 Workspace 관리자에게 문의하세요. 조직에서 OAuth만 허용하면 이 비밀번호 방식으로는 연결할 수 없습니다.

| 서비스 | 호스트           | 포트 및 보안              | 로그인 이름                           |
| ------ | ---------------- | ------------------------- | ------------------------------------- |
| IMAP   | `imap.gmail.com` | 993 TLS                   | Gmail 또는 Workspace 이메일 주소 전체 |
| SMTP   | `smtp.gmail.com` | 465 TLS 또는 587 STARTTLS | Gmail 또는 Workspace 이메일 주소 전체 |

Workspace의 사용자 지정 도메인에는 **Gmail**을 선택하세요. [Gmail 연결 가이드](/ko/providers/gmail-imap/)와 Google의 [IMAP](https://support.google.com/mail/answer/7126229)·[SMTP](https://support.google.com/a/answer/176600) 설정을 참고하세요.

## iCloud {#icloud}

AppleScript로 `Mail.app`을 제어하는 Apple Mail용 MCP 래퍼에는 macOS와 해당 앱이 필요합니다. 이 서버는 Windows, macOS, Linux에서 iCloud Mail에 직접 연결하고 계정별 변경 권한과 허용된 수신자를 적용합니다.

iCloud Mail을 활성화하고 Apple 계정에 이중 인증을 설정하세요. Apple 계정의 **로그인 및 보안 → 앱 전용 암호**에서 [앱 전용 암호를 생성](https://support.apple.com/en-us/102654)하고 두 연결에 같은 값을 사용하세요.

| 서비스 | 호스트             | 포트 및 보안 | 로그인 이름                                                |
| ------ | ------------------ | ------------ | ---------------------------------------------------------- |
| IMAP   | `imap.mail.me.com` | 993 TLS      | 일반적으로 `@` 앞부분. 필요한 경우 iCloud 이메일 주소 전체 |
| SMTP   | `smtp.mail.me.com` | 587 STARTTLS | iCloud Mail 이메일 주소 전체                               |

이메일 주소와 로그인 이름은 별도 필드입니다. 필요한 경우 IMAP 로그인 이름만 줄여 입력하세요. [iCloud Mail 연결 가이드](/ko/providers/icloud-mail/)와 [Apple의 메일 서버 설정](https://support.apple.com/en-us/102525)을 참고하세요.

## Yahoo {#yahoo}

앱 비밀번호를 만들 수 있는 Yahoo Mail 계정이 필요합니다. **Yahoo Account Security → External connections → Create app password**에서 앱 이름을 지정하고 비밀번호를 발급받아 IMAP과 SMTP에 모두 사용하세요. 발급할 수 없다면 [Yahoo 앱 비밀번호 안내](https://help.yahoo.com/kb/SLN15241.html)를 참고하세요.

| 서비스 | 호스트                | 포트 및 보안 | 로그인 이름            |
| ------ | --------------------- | ------------ | ---------------------- |
| IMAP   | `imap.mail.yahoo.com` | 993 TLS      | Yahoo 이메일 주소 전체 |
| SMTP   | `smtp.mail.yahoo.com` | 465 TLS      | Yahoo 이메일 주소 전체 |

Yahoo Mail은 별도 계정으로 추가하고 도구 호출에서는 계정 별칭으로 지정하세요. 접근을 철회하려면 Yahoo 계정 보안에서 앱 비밀번호를 삭제하세요. [Yahoo 메일 서버 설정](https://help.yahoo.com/kb/SLN4075.html)을 참고하세요.

## Fastmail {#fastmail}

IMAP·SMTP 접근을 지원하는 요금제가 필요합니다. Basic 요금제에는 이 프로토콜이 포함되지 않습니다. Fastmail의 **Settings → Privacy & Security**에서 **Mail** 접근 권한을 가진 앱 비밀번호를 만들고 두 연결에 사용하세요.

| 서비스 | 호스트              | 포트 및 보안              | 로그인 이름               |
| ------ | ------------------- | ------------------------- | ------------------------- |
| IMAP   | `imap.fastmail.com` | 993 TLS                   | Fastmail 로그인 주소 전체 |
| SMTP   | `smtp.fastmail.com` | 465 TLS 또는 587 STARTTLS | Fastmail 로그인 주소 전체 |

발신 별칭이 아닌 실제 Fastmail 로그인 주소를 사용하세요. 다른 IMAP 계정과 같은 로컬 카탈로그에서 권한과 수신자 정책을 관리하려면 `mcp-email-server`에 연결하세요. Fastmail 전용 MCP 서버도 설치했다면 작업에 맞는 서버를 명시적으로 선택하세요. [Fastmail 연결 가이드](/ko/providers/fastmail/)와 [서버 이름 및 포트](https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports)를 참고하세요.

## Zoho {#zoho}

IMAP을 허용하는 Zoho Mail 요금제와 조직 정책이 필요합니다. Zoho Mail의 **Mail Accounts**에서 메일함의 IMAP 접근을 활성화하세요. 이중 인증이나 연합 로그인을 사용하면 **Zoho Accounts → Security → App Passwords**에서 앱 비밀번호를 생성하세요.

| 서비스 | 개인용(미국 데이터 센터) | 사용자 지정 도메인의 유료 조직(미국 데이터 센터) | 포트 및 보안              |
| ------ | ------------------------ | ------------------------------------------------ | ------------------------- |
| IMAP   | `imap.zoho.com`          | `imappro.zoho.com`                               | 993 TLS                   |
| SMTP   | `smtp.zoho.com`          | `smtppro.zoho.com`                               | 465 TLS 또는 587 STARTTLS |

두 연결 모두 Zoho 이메일 주소 전체로 로그인합니다. 지역과 계정 종류에 따라 호스트가 다르므로 계정에 표시되는 값을 사용하세요. [Zoho의 IMAP·SMTP 설정](https://www.zoho.com/mail/help/imap-access.html)을 참고하세요.

## Proton Mail Bridge {#proton-mail-bridge}

[Bridge를 지원하는 Proton Mail 요금제](https://proton.me/mail/bridge)가 필요합니다. Bridge와 MCP 프로세스는 같은 환경에서 실행하세요. 호스트의 `127.0.0.1`과 컨테이너의 `127.0.0.1`은 서로 다릅니다.

Bridge에 로그인한 뒤 주소를 선택하고 **Mailbox details**에서 Bridge 로그인 이름, 비밀번호, 포트, 연결 보안 방식을 확인하세요. Proton 계정 비밀번호와 Bridge 비밀번호는 서로 다릅니다.

| 서비스 | 일반적인 호스트 | 기본 포트 | 연결 보안과 로그인 이름                               |
| ------ | --------------- | --------- | ----------------------------------------------------- |
| IMAP   | `127.0.0.1`     | 1143      | Bridge에 표시된 TLS 또는 STARTTLS, Bridge 로그인 이름 |
| SMTP   | `127.0.0.1`     | 1025      | Bridge에 표시된 TLS 또는 STARTTLS, Bridge 로그인 이름 |

**Proton Bridge** 프리셋은 로컬 STARTTLS 기본값을 제안합니다. **Mailbox details**에 표시된 실제 [포트](https://proton.me/support/port-already-occupied-error)와 보안 방식에 맞추세요. Bridge는 [자체 서명 인증서](https://proton.me/support/bridge-ssl-connection-issue)를 사용합니다. 인증서 확인에 실패하면 설정을 바꾸기 전에 [신뢰할 수 있는 루프백 브리지 예외](/ko/security/#tls-certificate-verification)를 읽으세요. 두 연결을 확인하는 절차는 [Proton Mail Bridge 연결 가이드](/ko/providers/proton-mail-bridge/)를 참고하세요.

## Outlook.com 및 Microsoft 365 {#outlook-microsoft-365}

Outlook.com, Hotmail, Live, Exchange Online의 IMAP에는 OAuth2가 필요합니다. `mcp-email-server`는 비밀번호 기반 IMAP 로그인을 사용하므로 이 엔드포인트에 직접 연결할 수 없습니다. 앱 비밀번호는 OAuth2를 대체하지 못하며, 테넌트에서 SMTP AUTH를 활성화해도 비밀번호 기반 IMAP은 사용할 수 없습니다.

| 메일 서비스                     | IMAP                            | SMTP                                 | 로그인 이름      |
| ------------------------------- | ------------------------------- | ------------------------------------ | ---------------- |
| Outlook.com, Hotmail, Live      | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | 이메일 주소 전체 |
| Microsoft 365 / Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | 이메일 주소 전체 |

조직에서 비밀번호를 지원하는 별도 IMAP 서비스를 제공한다면 관리자에게 값을 받아 [직접 설정](/ko/providers/#custom-imap-smtp)하고 그 엔드포인트에서만 `account test`를 실행하세요. Microsoft의 [Outlook.com 설정](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com)과 [Exchange Online 인증 안내](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online)를 참고하세요.

## QQ Mail {#qq-mail}

QQ 웹메일의 **설정 → 계정**에서 **POP3/IMAP/SMTP** 또는 타사 클라이언트 접근 메뉴를 찾아 IMAP/SMTP를 켜세요. 본인 확인 후 발급받은 클라이언트 인증 코드(授权码)를 비밀번호로 사용하세요. [QQ Mail 도움말](https://service.mail.qq.com/)을 참고하세요.

| 서비스 | 호스트        | 포트 및 보안 | 로그인 이름              |
| ------ | ------------- | ------------ | ------------------------ |
| IMAP   | `imap.qq.com` | 993 TLS      | QQ Mail 이메일 주소 전체 |
| SMTP   | `smtp.qq.com` | 465 TLS      | QQ Mail 이메일 주소 전체 |

`imap.qq.com`의 비 ASCII 검색어는 자동으로 따옴표로 감싼 UTF-8로 전송합니다. [QQ Mail 및 NetEase 연결 가이드](/ko/providers/qq-netease-mail/)와 [IMAP 검색 문제 해결](/ko/troubleshooting/#metadata-index-warnings-or-query_too_broad)을 참고하세요.

## NetEase 163·126·Yeah Mail {#netease}

웹메일 설정의 **POP3/SMTP/IMAP**에서 IMAP/SMTP를 활성화하고 [클라이언트 인증 코드](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b)를 발급받으세요. 두 연결에 이 코드(授权密码)를 비밀번호로 사용하세요. 기업용 메일은 별도 설정을 확인하세요.

| 도메인     | IMAP (993 TLS)  | SMTP (465 TLS)  | 로그인 이름              |
| ---------- | --------------- | --------------- | ------------------------ |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | NetEase 이메일 주소 전체 |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | NetEase 이메일 주소 전체 |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | NetEase 이메일 주소 전체 |

제공업체가 IMAP `ID` 확장 지원을 알리면 서버가 간단한 `ID`를 자동으로 보냅니다. 제목·발신자·수신자로 검색했는데 있는 메시지가 누락된다면 `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`과 [로컬 헤더 검색의 제약](/ko/troubleshooting/#metadata-index-warnings-or-query_too_broad)을 확인하세요. [IMAP 식별 및 로컬 헤더 검색 가이드](/ko/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search)와 [NetEase 서버 설정표](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac22b85ac2e7c90cd63)도 참고하세요.

## Alibaba Mail(Aliyun) {#aliyun-mail}

관리자가 타사 메일 클라이언트 접근을 허용해야 합니다. 웹메일의 타사 클라이언트 및 보안 설정을 확인하세요. 별도 클라이언트 보안 비밀번호가 필요한 조직에서는 발급받은 비밀번호를 웹메일 비밀번호 대신 사용하세요.

| 서비스 | 중국 본토 호스트       | 포트 및 보안 | 로그인 이름      |
| ------ | ---------------------- | ------------ | ---------------- |
| IMAP   | `imap.qiye.aliyun.com` | 993 TLS      | 이메일 주소 전체 |
| SMTP   | `smtp.qiye.aliyun.com` | 465 TLS      | 이메일 주소 전체 |

회사 도메인에는 **Alibaba Mail**을 선택하세요. 다른 지역에서 호스팅하는 메일함은 [Alibaba의 지역별 호스트 목록](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information)을 확인하세요. [Alibaba Mail 자체 클라우드 MCP](https://help.aliyun.com/en/document_detail/2925708.html)는 Alibaba 메일함 도구에 대한 접근을 허가하는 별도 서비스입니다. 이 로컬 서버는 IMAP·SMTP를 사용하며 다른 메일 계정과 같은 카탈로그에서 관리할 수 있습니다.
**헤더 검색.** [#355](https://github.com/Wh1isper/mcp-email-server/issues/355)에서 `imap.qiye.aliyun.com`은 헤더 필터가 포함된 IMAP `SEARCH`에 `BAD`를 반환했습니다. 이 호스트와 [Alibaba가 안내하는 이전 주소](https://help.aliyun.com/en/document_detail/36576.html)인 `imap.mxhichina.com`은 제목, 보낸 사람, 받는 사람 필터에 기본적으로 `local`을 사용합니다. 다른 호스트의 기본값은 `server`입니다. `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` 또는 레거시 계정 필드 `imap_search_mode`를 `server`나 `local`로 지정하면 기본값을 바꿀 수 있습니다.

## Tencent Exmail {#tencent-exmail}

관리자가 타사 IMAP/SMTP 접근을 허용해야 합니다. 웹메일의 송수신 설정에서 이 기능을 켜세요. 보안 로그인이 적용된 계정은 계정 연결·보안 설정에서 클라이언트 전용 비밀번호(客户端专用密码)를 발급받으세요. 그 외에는 관리자가 지정한 인증 정보를 사용하세요.

| 서비스 | 호스트               | 포트 및 보안 | 로그인 이름           |
| ------ | -------------------- | ------------ | --------------------- |
| IMAP   | `imap.exmail.qq.com` | 993 TLS      | 회사 이메일 주소 전체 |
| SMTP   | `smtp.exmail.qq.com` | 465 TLS      | 회사 이메일 주소 전체 |

회사 도메인에는 **Tencent Exmail**을 선택하세요. 개인용 **QQ Mail** 프리셋과는 별개입니다. [Tencent 기업 메일 클라이언트 설정](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25)을 참고하세요.

## 사용자 지정 IMAP/SMTP {#custom-imap-smtp}

[Namecheap Private Email](https://www.namecheap.com/support/knowledgebase/article.aspx/1179/2175/general-private-email-configuration-for-mail-clients-and-mobile-devices/) (`mail.privateemail.com`), [Purelymail](https://purelymail.com/docs/setup/technical), [Migadu](https://www.migadu.com/guides/), [Hostinger·Titan Email](https://www.hostinger.com/support/1583644-does-hostinger-support-pop3-imap-and-smtp/) 또는 Stalwart나 Dovecot에 SMTP 제출 서비스를 조합한 자체 호스팅 메일 서버에도 연결할 수 있습니다. MCP 프로세스에서 접근할 수 있고 비밀번호 로그인을 지원하는 IMAP이 필요하며, 발신하려면 SMTP 제출도 지원해야 합니다. 제공업체나 관리자가 지정한 호스트, 포트, TLS 방식과 인증 정보를 사용하세요. IMAP과 SMTP의 로그인 이름이나 비밀번호는 서로 다를 수 있습니다.

| 서비스 | 호스트             | 일반적인 조합             | 로그인 이름                   |
| ------ | ------------------ | ------------------------- | ----------------------------- |
| IMAP   | 관리자가 지정한 값 | 993 TLS 또는 143 STARTTLS | 제공업체가 지정한 IMAP 로그인 |
| SMTP   | 관리자가 지정한 값 | 465 TLS 또는 587 STARTTLS | 제공업체가 지정한 SMTP 로그인 |

실제 호스트 이름, 포트, 보안 방식, 인증서가 일치하는지 확인하세요. 보낸편지함이나 임시보관함에 문제가 있다면 `list_mailboxes` 결과의 이름과 플래그를 확인하고 [메일함 가이드](/ko/guides/#save-messages-to-a-custom-sent-folder)를 참고하세요. `mcp-email-server account test <account> incoming`을 실행하고 SMTP도 설정했다면 `outgoing`을 확인하세요.

[Free Custom Domain Email](https://freecustomdomain.email/#setup)을 사용하려면
사용자 지정 IMAP/SMTP 설정을 선택하세요. Freemail의 **Mail apps**에서 앱
비밀번호를 만들고 표시된 서버 호스트 이름을 복사하세요. 기본값은
`mail.freecustomdomain.email`입니다. IMAP은 993 포트에서 TLS를 사용하고, 전체
메일 주소와 앱 비밀번호로 로그인합니다. 발신을 설정할 때는 동일한 인증
정보로 SMTP 465 포트의 TLS 또는 587 포트의 STARTTLS를 사용하세요.
