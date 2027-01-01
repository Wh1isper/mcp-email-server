---
title: "メールプロバイダー別の IMAP・SMTP 設定"
description: "Gmail、iCloud メール、Yahoo、Proton Mail Bridge、QQ メールなどの接続先と、アプリパスワードやクライアント認証コードの取得方法を確認できます。"
---

Claude Desktop や Claude Code で手持ちのメールを検索したり、下書きを作成したりする場合は、ローカルの MCP サーバー `mcp-email-server` に Gmail やほかの IMAP メールを登録できます。複数のアカウントをニックネームで区別し、まずは SMTP を無効にして読み取りから試せます。[セットアップ](/ja/getting-started/)と[権限・認証情報の扱い](/ja/security/)を確認してください。

`mcp-email-server ui` を起動し、**アカウント → アカウントを追加** を開きます。メールプロバイダーを選ぶか、メールアドレスを入力して既知のドメインと照合します。会社独自のドメインでは、プロバイダーを直接選んで所定のサーバー設定を適用してください。**設定ガイド** で必要な認証情報を確認し、アプリパスワードやクライアント認証コードも **パスワードまたはアプリパスワード** 欄に入力します。認証情報はローカルの管理画面か、自分で操作する CLI のプロンプトにのみ入力してください。チャットや MCP には渡しません。

**受信サーバー** の設定を確認し、送信する場合だけ **メール送信（SMTP）** を有効にします。送信には `send` 権限と、**設定 → アクセスとセキュリティ → 許可する宛先** への送信先の追加も必要です。

以下の表で **TLS** は最初から接続を暗号化する方式（プロバイダーによっては SSL/TLS と表記）、**STARTTLS** は接続後に TLS へ切り替える方式です。公開メールサーバーでは **サーバー証明書を検証する** をオンのままにします。独自ドメインでも、`imap.<domain>` や `smtp.<domain>` と推測せず、プロバイダーが指定するホスト名を使ってください。

保存したら、`mcp-email-server account test <account> incoming` の `<account>` をアカウントのニックネームに置き換えて実行します。SMTP も設定した場合は `outgoing` も確認します。このテストでメールは送信されません。最後に MCP クライアントで最近のメールを一覧表示します。認証や TLS のエラーは[接続のトラブルシューティング](/ja/troubleshooting/#managed-mode-does-not-start)を参照してください。

**送信済みメールのコピー.** 以下のサーバーで送受信のログイン名が同じ場合、**既定** では IMAP のコピーを追加しません。フォルダーを指定すると既定で保存します。**常に保存** はプロバイダーのコピーに残らない場合がある Bcc の宛先を保持します。**オフ** ではフォルダーを指定しても追加しません。

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

プロバイダーの設定により動作は異なります。`account test work outgoing` は `DATA` を送らないため、保存の確認はできません。

## Gmail {#gmail}

Google アカウントで 2 段階認証を有効にし、[アプリパスワード](https://support.google.com/accounts/answer/185833)を開いて `mcp-email-server` 用に生成します。個人向け Gmail では IMAP を有効にする操作は不要です。Google Workspace では組織の IMAP と認証ポリシーを確認し、アプリパスワードが表示されない場合は管理者に問い合わせてください。OAuth 専用のポリシーには、このパスワード認証では接続できません。

| サービス | ホスト           | ポート・暗号化              | ログイン名                                  |
| -------- | ---------------- | --------------------------- | ------------------------------------------- |
| IMAP     | `imap.gmail.com` | 993 TLS                     | Gmail または Workspace のメールアドレス全体 |
| SMTP     | `smtp.gmail.com` | 465 TLS または 587 STARTTLS | Gmail または Workspace のメールアドレス全体 |

独自ドメインの Workspace でも **Gmail** を選びます。複数の Gmail アカウントを Claude で使う手順や、Google の OAuth 接続との違いは、[Gmail の IMAP・SMTP ガイド（英語）](/providers/gmail-imap/)を参照してください。クライアント側は [Claude Desktop（英語）](/clients/claude-desktop/) または [Claude Code（英語）](/clients/claude-code/) の手順に沿って設定します。

## iCloud メール {#icloud}

iCloud メールを有効にし、Apple Account の 2 ファクタ認証を設定します。Apple Account にサインインし、**サインインとセキュリティ → アプリ用パスワード** で[アプリ用パスワードを生成](https://support.apple.com/en-us/102654)して、IMAP と SMTP の両方に使います。この方法は iCloud のサーバーに直接接続するため、Windows・macOS・Linux のいずれでも Apple の「メール」アプリは不要です。

| サービス | ホスト             | ポート・暗号化 | ログイン名                                        |
| -------- | ------------------ | -------------- | ------------------------------------------------- |
| IMAP     | `imap.mail.me.com` | 993 TLS        | 通常は `@` より前の部分。必要に応じてアドレス全体 |
| SMTP     | `smtp.mail.me.com` | 587 STARTTLS   | iCloud メールアドレス全体                         |

メールアドレスとログイン名は別の項目です。詳しくは [Apple のメールサーバー設定](https://support.apple.com/en-us/102525)と [iCloud メールへの接続](/ja/providers/icloud-mail/)を参照してください。

## Yahoo {#yahoo}

Yahoo Mail のアプリパスワードを作成できるアカウントが必要です。Yahoo のアカウントセキュリティ画面で外部アプリ接続の設定を開き、[アプリパスワードを生成](https://help.yahoo.com/kb/SLN15241.html)して IMAP と SMTP の両方に使います。失効させる場合は、同じ画面でアプリパスワードを削除します。

| サービス | ホスト                | ポート・暗号化 | ログイン名                 |
| -------- | --------------------- | -------------- | -------------------------- |
| IMAP     | `imap.mail.yahoo.com` | 993 TLS        | Yahoo のメールアドレス全体 |
| SMTP     | `smtp.mail.yahoo.com` | 465 TLS        | Yahoo のメールアドレス全体 |

これは [Yahoo Mail のサーバー設定](https://help.yahoo.com/kb/SLN4075.html)です。

## Fastmail {#fastmail}

IMAP・SMTP が含まれるプランが必要です。Basic プランでは利用できません。Fastmail の **Settings → Privacy & Security** で **Mail** にアクセスできるアプリパスワードを作り、両方の接続で使います。ログイン名には送信用の別名ではなく、Fastmail への実際のログインアドレスを指定します。

| サービス | ホスト              | ポート・暗号化              | ログイン名                      |
| -------- | ------------------- | --------------------------- | ------------------------------- |
| IMAP     | `imap.fastmail.com` | 993 TLS                     | Fastmail のログインアドレス全体 |
| SMTP     | `smtp.fastmail.com` | 465 TLS または 587 STARTTLS | Fastmail のログインアドレス全体 |

プランと送信元の別名については [Fastmail への接続](/ja/providers/fastmail/)を参照してください。

## Zoho {#zoho}

IMAP を利用できるプランと組織ポリシーが必要です。Zoho Mail の **Mail Accounts** で IMAP を有効にします。2 要素認証や連携ログインを使う場合は、**Zoho Accounts → Security → App Passwords** でアプリパスワードを生成します。ログイン名はいずれも Zoho のメールアドレス全体です。

| サービス | 個人用（米国データセンター） | 独自ドメインの有料組織（米国データセンター） | ポート・暗号化              |
| -------- | ---------------------------- | -------------------------------------------- | --------------------------- |
| IMAP     | `imap.zoho.com`              | `imappro.zoho.com`                           | 993 TLS                     |
| SMTP     | `smtp.zoho.com`              | `smtppro.zoho.com`                           | 465 TLS または 587 STARTTLS |

ホスト名はリージョンやアカウント種別で異なります。[Zoho の IMAP・SMTP ガイド](https://www.zoho.com/mail/help/imap-access.html)を参照し、アカウントの画面に表示される設定を使います。

## Proton Mail Bridge {#proton-mail-bridge}

[Bridge 対応の Proton Mail プラン](https://proton.me/mail/bridge)が必要です。Bridge と MCP プロセスは、同じループバックアドレスにアクセスできる環境で実行します。ホストとコンテナの `127.0.0.1` は別です。

Bridge にサインインして対象アドレスを選び、**Mailbox details** に表示される Bridge 専用のユーザー名、パスワード、ポート、暗号化方式を確認します。Proton アカウント本体のパスワードは使いません。

| サービス | 通常のホスト | 既定ポート | 暗号化・ログイン名                                           |
| -------- | ------------ | ---------- | ------------------------------------------------------------ |
| IMAP     | `127.0.0.1`  | 1143       | Bridge に表示される TLS または STARTTLS、Bridge のユーザー名 |
| SMTP     | `127.0.0.1`  | 1025       | Bridge に表示される TLS または STARTTLS、Bridge のユーザー名 |

**Proton Bridge** のプリセットはローカル接続の STARTTLS を提案します。実際のポートと暗号化方式は Bridge の表示に合わせてください。Bridge の自己署名証明書で検証エラーが出る場合は、設定を変更する前に[信頼できるローカルブリッジでの例外](/ja/security/#tls-certificate-verification)を確認してください。詳しい手順は [Proton Mail Bridge の接続ガイド](/ja/providers/proton-mail-bridge/)を参照してください。

## Outlook.com と Microsoft 365 {#outlook-microsoft-365}

Outlook.com、Hotmail、Live、Exchange Online の IMAP には OAuth2 が必要です。`mcp-email-server` のパスワード認証ではこれらのメールボックスに直接接続できません。アプリパスワードは OAuth2 の代わりにならず、テナントで SMTP AUTH を有効にしてもパスワードによる IMAP ログインは使えません。

| メールボックス                 | IMAP                            | SMTP                                 | ログイン名         |
| ------------------------------ | ------------------------------- | ------------------------------------ | ------------------ |
| Outlook.com、Hotmail、Live     | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | メールアドレス全体 |
| Microsoft 365／Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | メールアドレス全体 |

上記は Microsoft が案内する接続先です。詳細は [Outlook.com の設定](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com)と [Exchange Online の認証](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online)を参照してください。組織がパスワード認証に対応する別の IMAP サーバーを運用している場合に限り、管理者から設定を取得して[手動で接続](/ja/providers/#custom-imap-smtp)し、その接続先でテストします。

## QQ メール {#qq-mail}

QQ のウェブメールで **Settings → Accounts** を開き、**POP3/IMAP/SMTP** または外部クライアント向けの設定で IMAP・SMTP を有効にします。本人確認を済ませ、発行されたクライアント認証コード（授权码）をパスワード欄に入力します。

| サービス | ホスト        | ポート・暗号化 | ログイン名            |
| -------- | ------------- | -------------- | --------------------- |
| IMAP     | `imap.qq.com` | 993 TLS        | QQ メールアドレス全体 |
| SMTP     | `smtp.qq.com` | 465 TLS        | QQ メールアドレス全体 |

`imap.qq.com` で非 ASCII 文字を検索するときは、自動で引用符付きの UTF-8 を使います。詳しくは [QQ メールと NetEase のガイド](/ja/providers/qq-netease-mail/)を参照してください。

## NetEase 163・126・Yeah メール {#netease}

ウェブメールの **POP3/SMTP/IMAP** 設定で IMAP・SMTP を有効にし、クライアント認証コードを生成します。同じコードを IMAP と SMTP のパスワード欄に入力します。法人向けメールは接続先が異なるため、契約先の設定を確認してください。

| ドメイン   | IMAP（993 TLS） | SMTP（465 TLS） | ログイン名         |
| ---------- | --------------- | --------------- | ------------------ |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | メールアドレス全体 |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | メールアドレス全体 |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | メールアドレス全体 |

接続先が IMAP `ID` への対応を通知した場合、サーバーは簡潔なクライアント情報を `ID` コマンドで自動送信します。件名、From、To を条件にした検索で既知のメールが見つからない場合は、[ローカルヘッダー検索](/ja/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search)で `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local` の設定と制限を確認してください。

## Alibaba Mail（Aliyun） {#aliyun-mail}

管理者が外部メールクライアントからのアクセスを許可している必要があります。ウェブメールの外部クライアント設定とセキュリティ設定を開き、組織がクライアント専用パスワードを求めている場合は、発行したパスワードをウェブメール用パスワードの代わりに使います。

| サービス | 中国本土向けホスト     | ポート・暗号化 | ログイン名         |
| -------- | ---------------------- | -------------- | ------------------ |
| IMAP     | `imap.qiye.aliyun.com` | 993 TLS        | メールアドレス全体 |
| SMTP     | `smtp.qiye.aliyun.com` | 465 TLS        | メールアドレス全体 |

独自ドメインのアカウントでも **Alibaba Mail** を選びます。中国本土以外にホストされている場合は、[Alibaba のリージョン別接続先一覧](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information)を参照してください。この連携は Alibaba のクラウド MCP サービスではなく、ローカルの `mcp-email-server` から IMAP・SMTP で接続します。
**ヘッダー検索。** [#355](https://github.com/Wh1isper/mcp-email-server/issues/355) では、`imap.qiye.aliyun.com` がヘッダーフィルター付きの IMAP `SEARCH` に `BAD` を返しました。このホストと [Alibaba が案内する旧アドレス](https://help.aliyun.com/en/document_detail/36576.html) `imap.mxhichina.com` では、件名・差出人・宛先のフィルターの既定値は `local` です。ほかのホストの既定値は `server` です。`MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` または旧形式のアカウント項目 `imap_search_mode` に `server` または `local` を指定して上書きできます。

## Tencent Exmail {#tencent-exmail}

管理者が外部クライアントからの IMAP・SMTP アクセスを許可した後、ウェブメールの送受信設定で有効にします。セキュアログインが有効な場合は、アカウントのセキュリティ設定でクライアント専用パスワード（客户端专用密码）を発行します。それ以外の場合は管理者が指定した認証情報を使います。

| サービス | ホスト               | ポート・暗号化 | ログイン名               |
| -------- | -------------------- | -------------- | ------------------------ |
| IMAP     | `imap.exmail.qq.com` | 993 TLS        | 会社のメールアドレス全体 |
| SMTP     | `smtp.exmail.qq.com` | 465 TLS        | 会社のメールアドレス全体 |

会社のドメインには **Tencent Exmail** を選びます。個人向けの **QQ Mail** とは別のプリセットです。詳しくは [Tencent の企業メールクライアント設定](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25)を参照してください。

## カスタム IMAP/SMTP {#custom-imap-smtp}

Namecheap Private Email（`mail.privateemail.com`）、Purelymail、Migadu、Hostinger、Titan Email、または Stalwart や Dovecot などを使った自前のメールサーバーも、標準の IMAP・SMTP を利用できれば手動で設定できます。MCP プロセスから到達できる、パスワード認証対応の IMAP 接続先が必要です。送信する場合は SMTP のメール投稿用接続先も用意します。

| サービス | ホスト                 | 一般的なポート・暗号化      | ログイン名                 |
| -------- | ---------------------- | --------------------------- | -------------------------- |
| IMAP     | 管理者が指定するホスト | 993 TLS または 143 STARTTLS | 指定された IMAP ログイン名 |
| SMTP     | 管理者が指定するホスト | 465 TLS または 587 STARTTLS | 指定された SMTP ログイン名 |

実際のホスト名、ポート、暗号化方式と証明書を管理者の案内に合わせます。IMAP と SMTP のログイン名や認証情報は別の場合があります。送信済みや下書きの保存先に問題がある場合は、`list_mailboxes` で名前とフラグを確認し、[送信済みフォルダーの設定](/ja/guides/#save-messages-to-a-custom-sent-folder)を参照してください。

[Free Custom Domain Email](https://freecustomdomain.email/#setup) を使う場合は、
カスタム IMAP/SMTP を選択します。Freemail の **Mail apps** でアプリパスワードを
発行し、表示されるホスト名を確認します。既定のホスト名は
`mail.freecustomdomain.email` です。IMAP はポート 993 の TLS を使い、メール
アドレス全体とアプリパスワードで認証します。送信を設定する場合は、SMTP の
ポート 465 の TLS、またはポート 587 の STARTTLS でも同じ認証情報を使います。
