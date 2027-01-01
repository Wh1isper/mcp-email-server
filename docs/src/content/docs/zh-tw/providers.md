---
title: "郵件服務供應商與 IMAP／SMTP 設定"
description: "查詢 Gmail、iCloud、Fastmail、QQ Mail 等服務的 IMAP／SMTP 主機、連接埠、TLS 模式和登入要求。"
---

取得供應商要求的 IMAP 登入憑證後，執行 `mcp-email-server ui`，選取 **帳號 → 新增帳號**。選擇供應商，或輸入電子郵件地址以比對已知網域；公司自訂網域請直接選擇供應商，以套用正確的預設值。依介面上的 **設定指南**，在 **密碼或應用程式密碼** 欄位輸入密碼、應用程式密碼、授權碼或用戶端專用密碼。核對 **收件伺服器**，只在需要寄信時開啟 **寄信（SMTP）**，並在 **設定 → 存取與安全性 → 允許的收件者** 設定收件者。請只在本機介面或自己的終端機輸入登入憑證，不要貼到聊天中或透過 MCP 傳遞。

下表的 **TLS** 指從連線建立時就加密，有些供應商會標為 SSL/TLS；**STARTTLS** 則是在建立連線後升級為 TLS。公開郵件伺服器應保持 **驗證伺服器憑證** 開啟。自訂網域請使用供應商公布的主機名稱，不要直接假定是 `imap.<domain>` 或 `smtp.<domain>`。

儲存後執行 `mcp-email-server account test <account> incoming`，將 `<account>` 換成帳號暱稱。若已設定 SMTP，也可用 `outgoing` 檢查登入，不會寄出郵件。接著在 MCP 用戶端列出近期郵件。若 TLS 或登入失敗，請參考[連線疑難排解](/zh-tw/troubleshooting/#imap-or-smtp-tls-fails)（英文）。

**寄件備份.** 下列伺服器的收發登入名稱相同時，**預設** 不另存 IMAP 副本；指定資料夾後預設會儲存。選擇 **一律儲存** 可保留密件副本（Bcc）收件者，服務商的副本可能省略這些資訊。選擇 **關閉** 則即使指定資料夾也不另存。

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

服務商設定可能不同。`account test work outgoing` 不傳送 `DATA`，無法驗證寄件備份。

## Gmail {#gmail}

Google 帳戶必須開啟兩步驟驗證，並可建立應用程式密碼。Google Workspace 帳戶還須符合組織的 IMAP 和驗證規則；個人 Gmail 不必另外開啟 IMAP。

在 Google 帳戶的[應用程式密碼](https://support.google.com/accounts/answer/185833)頁面，以 `mcp-email-server` 為名稱建立密碼。若沒有此選項，請洽 Workspace 管理員。只允許 OAuth 的帳戶無法使用這種密碼登入方式。

| 服務 | 主機             | 連接埠與連線安全性      | 登入名稱                     |
| ---- | ---------------- | ----------------------- | ---------------------------- |
| IMAP | `imap.gmail.com` | 993 TLS                 | 完整 Gmail 或 Workspace 地址 |
| SMTP | `smtp.gmail.com` | 465 TLS 或 587 STARTTLS | 完整 Gmail 或 Workspace 地址 |

Workspace 自訂網域同樣選用 **Gmail**。另見 [Gmail IMAP／SMTP 指南](/zh-tw/providers/gmail-imap/)（英文）、Google 的 [Gmail 用戶端設定](https://support.google.com/mail/answer/7126229)和 [SMTP 設定](https://support.google.com/a/answer/176600)。

## iCloud {#icloud}

本伺服器可在 Windows、macOS 或 Linux 上透過 IMAP／SMTP 直接連接 iCloud Mail。透過 AppleScript 操作 `Mail.app` 的其他 MCP 工具則需要 macOS 及「郵件」App。

先啟用 iCloud Mail 並為 Apple 帳號開啟雙重認證，再到 Apple 帳號的 **登入與安全性 → App 專用密碼**[產生密碼](https://support.apple.com/zh-tw/102654)。收件和寄件可使用同一組 App 專用密碼。

| 服務 | 主機               | 連接埠與連線安全性 | 登入名稱                                        |
| ---- | ------------------ | ------------------ | ----------------------------------------------- |
| IMAP | `imap.mail.me.com` | 993 TLS            | 通常是 `@` 前的部分，必要時改用完整 iCloud 地址 |
| SMTP | `smtp.mail.me.com` | 587 STARTTLS       | 完整 iCloud Mail 地址                           |

電子郵件地址和登入名稱是分開的欄位。若 IMAP 需要較短的名稱，只改 IMAP 的登入名稱。請參考 [Apple 的郵件伺服器設定](https://support.apple.com/zh-tw/102525)，或查看 [iCloud Mail 指南](/zh-tw/providers/icloud-mail/)（英文）的分開登入及 CLI 範例。各帳號仍可各自設定操作權限，寄信也會受到收件者允許清單限制。

## Yahoo {#yahoo}

Yahoo Mail 帳號須能建立應用程式密碼。在 Yahoo 的 **帳號安全性 → 外部連線** 建立一組應用程式密碼，供 IMAP 和 SMTP 共用。需要撤銷時，在同一頁刪除該密碼。若無法建立，請查看 [Yahoo 的應用程式密碼說明](https://help.yahoo.com/kb/SLN15241.html)。

| 服務 | 主機                  | 連接埠與連線安全性 | 登入名稱        |
| ---- | --------------------- | ------------------ | --------------- |
| IMAP | `imap.mail.yahoo.com` | 993 TLS            | 完整 Yahoo 地址 |
| SMTP | `smtp.mail.yahoo.com` | 465 TLS            | 完整 Yahoo 地址 |

若同時使用 Gmail 或 iCloud，請將 Yahoo Mail 新增為獨立帳號，並用暱稱識別信箱。另見 [Yahoo 的伺服器設定](https://help.yahoo.com/kb/SLN4075.html)。

## Fastmail {#fastmail}

Fastmail 帳號須使用包含 IMAP／SMTP 的方案；Basic 方案不提供這兩種通訊協定。前往 **設定 → 隱私權與安全性**，建立具備 **Mail** 存取權的應用程式密碼，供兩項服務使用。

| 服務 | 主機                | 連接埠與連線安全性      | 登入名稱               |
| ---- | ------------------- | ----------------------- | ---------------------- |
| IMAP | `imap.fastmail.com` | 993 TLS                 | 完整 Fastmail 登入地址 |
| SMTP | `smtp.fastmail.com` | 465 TLS 或 587 STARTTLS | 完整 Fastmail 登入地址 |

用實際的登入地址，不要用寄件別名登入。另見 [Fastmail 的主機與連接埠說明](https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports)及 [Fastmail 設定指南](/zh-tw/providers/fastmail/)（英文）。若同時安裝 Fastmail 專用的 MCP 伺服器，使用時請明確選擇要用哪一個，以免混用工具和權限。

## Zoho {#zoho}

確認 Zoho Mail 方案和組織規則允許 IMAP，再到信箱的 **Mail Accounts** 設定啟用 IMAP。若使用雙重認證或同盟登入，請到 **Zoho Accounts → Security → App Passwords** 建立應用程式密碼。兩項服務都使用完整 Zoho 電子郵件地址登入。

| 服務 | 個人帳號（美國資料中心） | 付費組織自訂網域（美國資料中心） | 連接埠與連線安全性      |
| ---- | ------------------------ | -------------------------------- | ----------------------- |
| IMAP | `imap.zoho.com`          | `imappro.zoho.com`               | 993 TLS                 |
| SMTP | `smtp.zoho.com`          | `smtppro.zoho.com`               | 465 TLS 或 587 STARTTLS |

主機因地區和帳號類型而異，請以帳號顯示的設定為準。另見 [Zoho 的 IMAP／SMTP 設定](https://www.zoho.com/mail/help/imap-access.html)。

## Proton Mail Bridge {#proton-mail-bridge}

需有[支援 Bridge 的 Proton Mail 方案](https://proton.me/mail/bridge)。Bridge 和 MCP 程序須在同一環境執行；主機上的 `127.0.0.1` 和容器內的 `127.0.0.1` 並不相同。

安裝 Bridge 並登入後，選擇要連線的地址，開啟 **Mailbox details**，核對該地址的 Bridge 使用者名稱、密碼、連接埠及連線安全性。請使用 Bridge 密碼，而非 Proton 帳號密碼。

| 服務 | 常用主機    | 預設連接埠 | 連線安全性與登入名稱                                         |
| ---- | ----------- | ---------- | ------------------------------------------------------------ |
| IMAP | `127.0.0.1` | 1143       | 使用 Bridge 顯示的 TLS 或 STARTTLS，並填寫 Bridge 使用者名稱 |
| SMTP | `127.0.0.1` | 1025       | 使用 Bridge 顯示的 TLS 或 STARTTLS，並填寫 Bridge 使用者名稱 |

**Proton Bridge** 預設選項會填入本機 STARTTLS 建議值，仍應以 **Mailbox details** 顯示的[連接埠](https://proton.me/support/port-already-occupied-error)和模式為準。Bridge 使用[自我簽署的伺服器憑證](https://proton.me/support/bridge-ssl-connection-issue)；若驗證失敗，請先讀取[受信任本機 Bridge 的例外條件](/zh-tw/security/#tls-certificate-verification)，不要關閉遠端服務的憑證驗證。另見 [Bridge 設定與疑難排解](/zh-tw/providers/proton-mail-bridge/)（英文）。

## Outlook.com 與 Microsoft 365 {#outlook-microsoft-365}

Outlook.com、Hotmail、Live 和 Exchange Online 的 IMAP 需要 OAuth2。`mcp-email-server` 使用密碼驗證，無法直接連接這些信箱。應用程式密碼無法取代 OAuth2；在租用戶啟用 SMTP AUTH 也不會恢復 IMAP 的密碼登入。

| 信箱                           | IMAP                            | SMTP                                 | 登入名稱     |
| ------------------------------ | ------------------------------- | ------------------------------------ | ------------ |
| Outlook.com、Hotmail、Live     | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | 完整信箱地址 |
| Microsoft 365／Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | 完整信箱地址 |

上表供辨識端點。如果組織另有支援密碼登入的 IMAP 服務，請向管理員索取其設定，依[自訂 IMAP／SMTP](/zh-tw/providers/#custom-imap-smtp)填寫，並只對該服務執行登入測試。另見 [Outlook.com 的郵件設定](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com)及 [Exchange Online 的驗證說明](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online)。

## QQ Mail {#qq-mail}

在 QQ Mail 網頁版的 **設定 → 帳戶** 找到 **POP3/IMAP/SMTP** 或第三方用戶端存取選項，開啟 IMAP／SMTP 並完成驗證，將產生的用戶端授權碼填入密碼欄位。另見 [QQ Mail 說明中心](https://service.mail.qq.com/)。

| 服務 | 主機          | 連接埠與連線安全性 | 登入名稱          |
| ---- | ------------- | ------------------ | ----------------- |
| IMAP | `imap.qq.com` | 993 TLS            | 完整 QQ Mail 地址 |
| SMTP | `smtp.qq.com` | 465 TLS            | 完整 QQ Mail 地址 |

在 `imap.qq.com` 執行含非 ASCII 字元的 IMAP 搜尋時，伺服器會自動用加引號的 UTF-8 格式送出查詢。另見 [QQ Mail 與 NetEase 指南](/zh-tw/providers/qq-netease-mail/)及[搜尋疑難排解](/zh-tw/troubleshooting/#metadata-index-warnings-or-query_too_broad)（英文）。

## NetEase 163、126 與 Yeah Mail {#netease}

在 NetEase（網易）網頁版信箱的 **POP3/SMTP/IMAP** 設定開啟 IMAP／SMTP，並產生[用戶端授權碼](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b)，作為兩項服務的密碼。企業信箱有自己的設定。

| 網域       | IMAP（993 TLS） | SMTP（465 TLS） | 登入名稱          |
| ---------- | --------------- | --------------- | ----------------- |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | 完整 NetEase 地址 |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | 完整 NetEase 地址 |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | 完整 NetEase 地址 |

當供應商宣告支援時，伺服器會自動送出精簡的 IMAP `ID`。若以主旨、`From` 或 `To` 搜尋卻找不到已知郵件，請參考[識別資訊與本機標頭搜尋](/zh-tw/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search)（英文），了解 `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local` 的適用範圍和限制。另見 [NetEase 的伺服器清單](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac22b85ac2e7c90cd63)。

## Alibaba Mail（阿里雲企業信箱） {#aliyun-mail}

管理員須允許第三方用戶端存取。在網頁版信箱檢查第三方用戶端與安全性設定；若組織要求專用安全密碼，請依指示建立，使用該密碼而非網頁版登入密碼。

| 服務 | 中國大陸主機           | 連接埠與連線安全性 | 登入名稱     |
| ---- | ---------------------- | ------------------ | ------------ |
| IMAP | `imap.qiye.aliyun.com` | 993 TLS            | 完整信箱地址 |
| SMTP | `smtp.qiye.aliyun.com` | 465 TLS            | 完整信箱地址 |

公司網域請選擇 **Alibaba Mail**。其他地區請查詢[官方主機清單](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information)。[Alibaba Mail 的雲端 MCP 服務](https://help.aliyun.com/en/document_detail/2925708.html)授權代理程式使用該供應商的信箱工具；這裡則是在本機透過 IMAP／SMTP 連線，可和 Gmail、QQ Mail 等帳號共用同一帳號儲存區。
**郵件標頭搜尋。** 在 [#355](https://github.com/Wh1isper/mcp-email-server/issues/355) 中，`imap.qiye.aliyun.com` 對帶有標頭篩選條件的 IMAP `SEARCH` 傳回 `BAD`。此主機和 [Alibaba 文件列出的舊版地址](https://help.aliyun.com/en/document_detail/36576.html) `imap.mxhichina.com` 預設以 `local` 篩選主旨、寄件者和收件者，其他主機預設為 `server`。可將 `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` 或舊版帳號欄位 `imap_search_mode` 明確設為 `server` 或 `local`，覆寫預設值。

## Tencent Exmail（騰訊企業信箱） {#tencent-exmail}

管理員須允許第三方 IMAP／SMTP，再到網頁版收發信設定啟用該服務。若帳號已啟用安全登入，請在帳號綁定或安全性設定產生用戶端專用密碼；否則請使用管理員指定的信箱登入憑證。

| 服務 | 主機                 | 連接埠與連線安全性 | 登入名稱         |
| ---- | -------------------- | ------------------ | ---------------- |
| IMAP | `imap.exmail.qq.com` | 993 TLS            | 完整公司信箱地址 |
| SMTP | `smtp.exmail.qq.com` | 465 TLS            | 完整公司信箱地址 |

公司網域請選擇 **Tencent Exmail**，不要選個人用的 **QQ Mail**。另見[騰訊的企業信箱用戶端設定](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25)。

## 自訂 IMAP／SMTP {#custom-imap-smtp}

只要 MCP 程序連得到支援密碼驗證的 IMAP 端點，就可以手動設定；寄信則另需可連線的 SMTP 郵件提交端點。例如 [Namecheap Private Email](https://www.namecheap.com/support/knowledgebase/article.aspx/1179/2175/general-private-email-configuration-for-mail-clients-and-mobile-devices/)（`mail.privateemail.com`）、[Purelymail](https://purelymail.com/docs/setup/technical)、[Migadu](https://www.migadu.com/guides/)、[Hostinger 或 Titan Email](https://www.hostinger.com/support/1583644-does-hostinger-support-pop3-imap-and-smtp/)，或自架的 Stalwart、搭配 SMTP 提交服務的 Dovecot。IMAP 和 SMTP 可能各用不同的登入名稱及密碼，請以供應商或管理員提供的資料為準。

| 服務 | 主機       | 常見的連接埠與連線安全性 | 登入名稱                   |
| ---- | ---------- | ------------------------ | -------------------------- |
| IMAP | 管理員指定 | 993 TLS 或 143 STARTTLS  | 供應商提供的 IMAP 登入名稱 |
| SMTP | 管理員指定 | 465 TLS 或 587 STARTTLS  | 供應商提供的 SMTP 登入名稱 |

核對實際的主機名稱、連接埠、連線安全性及伺服器憑證後，再執行 `incoming` 測試；若有設定 SMTP，再測試 `outgoing`。若「寄件備份」或草稿資料夾運作不如預期，可透過 `list_mailboxes` 檢查資料夾名稱與旗標，並參考[自訂寄件備份資料夾](/zh-tw/guides/#save-messages-to-a-custom-sent-folder)（英文）。

使用 [Free Custom Domain Email](https://freecustomdomain.email/#setup) 時，選擇
自訂 IMAP/SMTP。在 Freemail 的 **Mail apps** 建立應用程式密碼，並複製頁面顯示的
伺服器名稱。預設伺服器為 `mail.freecustomdomain.email`。IMAP 使用 993 連接埠和
TLS，以完整信箱地址與應用程式密碼登入。若要寄信，SMTP 使用相同的認證資料，
可選擇 465 連接埠的 TLS 或 587 連接埠的 STARTTLS。
