---
title: "はじめに：ローカルメール MCP サーバーのセットアップ"
description: "uvx とローカル管理画面でメールアカウントを設定し、Claude、Codex、Cursor などに接続します。接続確認、移行、Docker での起動方法も説明します。"
---

メールアカウントを 1 つ設定し、MCP クライアントをローカルの stdio で接続します。複数アカウントの設定やブラウザーのない環境での運用については、[設定](/ja/configuration/)を参照してください。

## 必要なもの {#requirements}

- Python 3.11 以降。このリポジトリでは Python 3.11～3.15 でテストしています。
- メールアカウントの IMAP 認証情報。メールを送信する場合は SMTP の認証情報も必要です。[メールプロバイダーの設定](/ja/providers/)で確認できます。
- MCP 対応クライアント。

[uv](https://docs.astral.sh/uv/) を使うと、パッケージを常設せずに `uvx` で PyPI の公開版を実行できます。

## 管理画面でアカウントを設定する {#configure-an-account-with-the-ui}

自分のターミナルで次を実行します。

```bash
uvx mcp-email-server@latest ui
```

ブラウザーで管理画面を使用している間は、ターミナルを閉じないでください。管理画面は `127.0.0.1` で待ち受け、ブラウザーでワンタイムリンクを開きます。自分で開く場合は `--no-open` を指定し、接続中の対話型ターミナルに表示されたリンクを使います。認証情報とワンタイムリンクはチャットや MCP に渡さないでください。

日本語に切り替えるには、画面上部の **表示言語** で **日本語** を選びます。変更しても編集中の内容は失われません。**自動（ブラウザーの言語）** ではブラウザーの優先順で最初の対応言語を使い、該当しなければ英語になります。手動の言語設定を次回も使うには、同じブラウザープロファイルで開き、`--port PORT` で毎回同じポートを指定します。既定では起動のたびに一時ポートが割り当てられます。

1. **アカウント → アカウントを追加** を開きます。メールプロバイダーを選ぶか、既知のドメインのメールアドレスを入力します。会社独自のドメインを使う場合は、プロバイダーを直接選ぶと対応するサーバー設定が入ります。**設定ガイド** に従い、パスワード、アプリパスワード、またはクライアント認証コードをローカルで入力します。初回起動時には、アクセスを制限したローカルの保存領域を準備します。旧設定が見つかった場合は **旧設定のインポート** で内容を確認してから取り込めます。
2. **受信サーバー** の設定を確認します。送信が必要な場合だけ **メール送信（SMTP）** を有効にし、送信用の認証情報を入力します。`send` 権限を確認し、**設定 → アクセスとセキュリティ → 許可する宛先** に送信先を追加します。宛先の許可リストが空の場合、SMTP を有効にしても送信できません。
3. 設定を保存します。認証情報の変更には **パスワード** を、メール操作の権限、下書き用メールボックス、IMAP タグの設定には **権限とタグ** を使います。**設定 → 診断とセットアップ** ではローカルのアカウントや検索の状態を確認できます。メールプロバイダーへのログインは、後述の CLI コマンドで確認します。

新規の管理カタログではサーバー上のファイルの添付が無効です。必要な場合は **設定 → アクセスとセキュリティ → サーバー上のファイルを添付** で **指定ディレクトリのみ** を選び、専用のフォルダーを追加します。 [サーバー上のファイルを添付](/ja/security/#local-attachment-sources)

### チェックアウトしたソースから実行する {#version-availability}

チェックアウト先で `uv sync`、続いて `uv run mcp-email-server ui` を実行します。MCP クライアントからは、同じチェックアウトを指定して `uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio` を実行します。特にローカルデータベースのスキーマが更新される場合は、管理画面と MCP プロセスでバージョンをそろえてください。

## 管理モードの CLI でアカウントを設定する {#configure-an-account-with-the-managed-cli}

ブラウザーを使わずに SQLite の管理カタログを作成するには、CLI を固定パスにインストールして次を実行します。

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

パスワードは自分で操作するターミナルの入力プロンプトで渡します。コマンドライン引数には含めません。`account test` は接続診断専用で、ほかの管理操作を許可するものではありません。管理モードでは、[プラットフォームごとのファイル保護要件](/ja/security/#managed-credential-storage)を満たす必要があります。要件を満たせない場合、旧 TOML の平文保存や弱いファイル検査には切り替わりません。

旧設定の確認付きインポートが必要な場合を除き、新規初期化で管理モードが選択されます。`config status` に再起動が必要と表示されたら、MCP クライアントを再起動します。SMTP、標準入力、無効化、旧モードへの切り替えについては、[管理 CLI の設定](/ja/configuration/#managed-cli-setup)を参照してください。

## MCP クライアントを設定する {#configure-the-mcp-client}

ユーザー設定の `mcpServers` に次の項目を追加し、クライアントを再起動します。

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

[Claude Desktop](/ja/clients/claude-desktop/)、[Claude Code](/ja/clients/claude-code/)、[Codex](/ja/clients/codex/)、[OpenClaw](/ja/clients/openclaw/) の手順も参照してください。プラグインを利用する場合も、アカウントと認証情報は自分で操作するローカルの管理画面またはターミナルで管理します。

### Cursor {#cursor}

すべてのプロジェクトで使う場合は `~/.cursor/mcp.json`、特定のプロジェクトだけで使う場合はそのルートの `.cursor/mcp.json` に追加します。ファイルがある場合は既存の `mcpServers` に項目を追加します。Cursor を再起動し、MCP サーバー一覧に `mcp-email-server` が表示されることを確認します。それぞれの適用範囲は [Cursor の MCP 設定ガイド](https://cursor.com/guides/coding-agent-mcp)を参照してください。

### Hermes Agent {#hermes-agent}

[Hermes Agent への接続](/ja/clients/hermes-agent/)では、ローカル YAML の設定、`/reload mcp` での再読み込み、複数アカウントで取得件数を絞る方法を説明します。

## 接続を確認する {#verify-the-connection}

1. クライアントにメールアカウントの一覧を表示させます。`list_available_accounts` の結果から `can_receive=true` のアカウントを選びます。送信には `can_send=true` が必要です。一覧が空なら、自分で管理画面または CLI を開いて設定します。エージェントに認証情報を渡す必要はありません。
2. 対象アカウントの最近のメールを表示させます。クライアントは `list_emails_metadata` を使います。取得されたメールのデータをクライアントが扱うため、信頼できるクライアントだけを接続します。
3. 管理モードで SMTP を設定した場合は、送信前に `mcp-email-server account test ACCOUNT outgoing` を実行します。SMTP 認証後、設定済みのメールアドレスを `MAIL FROM` に使い、`RCPT TO` や `DATA` を送らずにトランザクションをリセットします。メールは送信されず、成功しても実際の配信は保証されません。管理画面にはプロバイダーへの接続テスト機能がありません。`send_email` がツール一覧に表示されていても送信権限があるとは限らないため、許可する宛先も確認してください。

メール操作に失敗した場合は、IMAP または SMTP のホスト、ポート、TLS モード、ログイン名、認証情報を確認します。詳しくは[トラブルシューティング](/ja/troubleshooting/)を参照してください。

## Local Email App V2 にアップグレードする {#upgrading-to-local-email-app-v2}

PyPI の 0.16.0 以前にあった `add_email_account` は、認証情報を受け取って旧 TOML 設定に書き込む MCP ツールです。V2 ではこのツールを削除しました。後継の MCP 管理ツールはありません。アップグレード前に、これを呼び出すプロンプトや自動化、クライアント側のツール許可設定を削除し、アップグレード後は各クライアントを再起動して `tools/list` を更新します。

既存の TOML アカウントは `legacy` モードで引き続き使えます。管理モードに移行する場合は、移行先を初期化し、`config import-legacy` でプレビューを確認してから明示的に反映します。アカウントをテストし、指示が出たらクライアントを再起動します。準備の段階では旧モードが選択されたままです。すべてのアカウント種別が対応しており、インポートが完全に成功した場合に限り、自動で管理モードに切り替わります。未対応のプロバイダーがある場合や反映に失敗した場合は旧モードが維持されます。

プレビューには実行時と同じ優先順位で適用される環境変数のアカウントやポリシーの上書きも含まれます。認証情報の値はプレビューに出ず、確認済みの反映時にのみ読み取られます。インポートで元の TOML や旧キーチェーン項目は変更されません。詳しくは[旧設定のインポート](/ja/configuration/#import-stored-legacy-configuration)を参照してください。

### 既存の管理カタログを更新する {#upgrading-an-existing-managed-catalog}

スキーマ v3～v8 の管理カタログは、新しいアプリケーションで初めて開くと v9 に移行します。既存の設定は維持されます。移行直後はメインのメールアドレスからのみ送信でき、アカウントの再登録は不要です。古いプロセスをすべて停止し、アクセスを制限した整合性のあるバックアップを取り、管理画面・CLI・MCP をまとめて更新します。旧バージョンは v9 を読めないため、パッケージだけを戻してもロールバックにはなりません。[v9 へのアップグレード手順](/ja/configuration/#upgrading-a-managed-catalog-to-v9)を参照してください。

OpenPGP/MIME メールを扱う場合は、stdio 限定の[ローカル PGP/MIME 復号](/ja/configuration/#local-pgpmime-decryption)を参照してください。

## パッケージをインストールして使う {#install-the-package-permanently}

`uvx` の代わりに、管理している Python 環境にインストールできます。

```bash
pip install mcp-email-server
mcp-email-server ui
```

MCP 設定の `command` を `mcp-email-server`、`args` を `["stdio"]` に変更します。クライアントの `PATH` に実行ファイルがなければ、`which mcp-email-server`（Windows では `where mcp-email-server`）で確認した絶対パスを指定します。Windows の管理ストレージには、検証可能な親ディレクトリがあるローカル固定 NTFS ドライブ上のパスを使います。[Windows のファイルシステム要件](/ja/security/#windows-filesystem-boundary)を参照してください。

## 公式コンテナイメージを使う {#run-the-official-container-image}

バージョン 1.6.2 以降は、Linux の `amd64` と `arm64` 向けに `ghcr.io/wh1isper/mcp-email-server` で公開されています。再現性が必要な運用ではバージョンタグを固定し、新しいリリースに追従する場合は `latest` を使います。旧 `ghcr.io/ai-zerolab/mcp-email-server` は更新されません。

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

エントリーポイントは `mcp-email-server`、既定のコマンドは `stdio` です。MCP クライアントから起動する場合は `-i` で標準入力を接続したままにします。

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
        "/absolute/path/to/mcp-email-server.env",
        "ghcr.io/wh1isper/mcp-email-server:1.6.2"
      ]
    }
  }
}
```

環境変数ファイルはソースツリーの外に置き、アクセス権を制限します。認証情報を Docker のビルド引数に含めないでください。環境変数だけでアカウントを設定する場合、コンテナの永続ストレージは不要です。

管理 CLI を使う場合は、POSIX ホストで自分が所有する非公開ディレクトリをバインドマウントし、自分の数値 UID・GID で実行します。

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

以降のアカウント管理とサーバー起動にも同じユーザー、環境変数、マウントを使います。コンテナ内の管理画面はそのコンテナのループバックからしか利用できず、Docker でポートを公開してもリモート管理はできません。ホストにインストールした管理画面を使うか、コンテナ内で管理 CLI を使います。

Streamable HTTP を使う場合は、コマンドを `streamable-http` に変更し、コンテナ内で `MCP_HOST=0.0.0.0` と待ち受けポートを指定します。外部クライアントの値に合わせて `MCP_ALLOWED_HOSTS` と `MCP_ALLOWED_ORIGINS` を設定してください。ローカルマシンの外に公開する前に、[リバースプロキシと認証](/ja/transports/#reverse-proxies)を確認します。

## 管理画面を使わず環境変数で設定する {#configure-without-the-ui}

コンテナ、CI、ブラウザーのない環境では、互換モードの設定として `MCP_EMAIL_SERVER_ACCOUNT_NAME`、`MCP_EMAIL_SERVER_EMAIL_ADDRESS`、`MCP_EMAIL_SERVER_PASSWORD`、`MCP_EMAIL_SERVER_IMAP_HOST` で IMAP アカウントを構成できます。SMTP の設定には `MCP_EMAIL_SERVER_SMTP_HOST` も必要です。利用できる項目は[環境変数一覧](/ja/configuration/#environment-variable-reference)を参照してください。

クライアントの JSON 設定やプロセスの環境変数に平文で置いた認証情報は、`credential_storage` で保護されません。クライアント、CI、コンテナ基盤のシークレット注入機能を優先してください。設定ファイルに直接書く必要がある場合は、アクセス権を制限し、バージョン管理や診断出力に含めないでください。管理モードに移す場合は、確認付きのインポートを使います。

## 次に読むページ {#next-steps}

- [設定](/ja/configuration/)：複数アカウント、TLS、CLI 設定。
- [MCP ツール](/ja/tools/)：使える操作、パラメーター、制限。
- [セキュリティ](/ja/security/)：送信先と差出人の許可リスト、認証情報の保管。
- [トランスポート](/ja/transports/)：stdio と HTTP の設定。

別名アドレスから送信する場合は、**アカウントの詳細 → 送信元アドレス** に追加します。詳しくは[送信元アドレスの設定](/ja/configuration/#sender-addresses)を参照してください。
