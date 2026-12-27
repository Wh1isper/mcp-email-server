---
title: "入門指南：設定本機郵件 MCP 伺服器"
description: "使用 uvx 和本機管理介面新增郵件帳號、連接 MCP 用戶端並驗證收發信；也涵蓋 CLI、Docker 與舊版設定移轉。"
---

先設定一個電子郵件帳號，再讓 MCP 用戶端透過 stdio 連線。若要在沒有圖形介面的環境設定、多帳號並用，或調整進階選項，請參考[設定](/zh-tw/configuration/)。請只連接你信任的用戶端，因為它看得到它讀取的郵件。

## 事前準備 {#requirements}

- Python 3.11 以上；本專案在 Python 3.11 到 3.15 上測試。
- [郵件服務供應商](/zh-tw/providers/)提供的 IMAP 登入憑證。若要寄信，另需 SMTP 登入憑證。
- 支援 MCP 的用戶端。
- 建議安裝 [uv](https://docs.astral.sh/uv/)，以便用 `uvx` 執行 PyPI 上最新的發布版本，無須永久安裝套件。

## 在本機介面新增帳號 {#configure-an-account-with-the-ui}

在自己的終端機執行：

```bash
uvx mcp-email-server@latest ui
```

使用時請保持終端機開啟。指令只在 `127.0.0.1` 接聽，並在瀏覽器開啟一次性設定連結。`--no-open` 會將連結顯示在互動式終端機，`--port PORT` 可指定本機迴路連接埠。請勿將登入憑證或一次性連結貼到聊天中，也不要透過 MCP 傳遞登入憑證。

在頂端的「介面語言」中選取 **繁體中文**，或使用 **自動（依瀏覽器語言）**。切換語言不會遺失尚未儲存的變更。自動模式依瀏覽器偏好選用第一個支援的語言，找不到時使用英文。若要在下次啟動時保留手動選取的語言，請使用相同的瀏覽器設定檔和連接埠；預設每次都會選用臨時連接埠。

1. 開啟 **帳號 → 新增帳號**。選擇郵件服務供應商，或輸入電子郵件地址以比對已知網域。公司自訂網域請直接選擇供應商，以套用正確的伺服器設定。依 **設定指南** 取得該服務要求的密碼、應用程式密碼或授權碼。首次執行會準備本機私人儲存區；若找到舊版設定，請選取 **匯入舊版設定**，核對後再複製。
2. 檢查 **收件伺服器** 的建議值。若需寄信，開啟 **寄信（SMTP）** 並輸入該服務的登入憑證；再到 **設定 → 存取與安全性 → 允許的收件者** 新增允許的地址。清單為空時無法寄信。只收信時不必設定 SMTP。
3. 儲存變更。日後可在帳號的 **密碼** 頁面更新登入憑證，或在 **權限與標籤** 自訂操作權限、設定草稿資料夾或修改 IMAP 標籤。**設定 → 診斷與設定** 可檢查本機帳號狀態及搜尋功能；要驗證供應商登入，請使用下方的 CLI 指令。

新建的受管理目錄預設禁止附加伺服器上的檔案。如有需要，在 **設定 → 存取與安全性 → 附加此伺服器上的檔案** 選擇 **僅允許指定目錄**，並新增專用資料夾。 [附加此伺服器上的檔案](/zh-tw/security/#local-attachment-sources)

### 從原始碼工作目錄執行 {#version-availability}

在工作目錄執行 `uv sync`，再執行 `uv run mcp-email-server ui`。在 MCP 用戶端使用同一份原始碼的 `uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio`。介面和 MCP 程序應使用同一版本，尤其是升級會變更本機資料庫結構時。

## 透過 CLI 設定受管理帳號 {#configure-an-account-with-the-managed-cli}

若要明確指定 SQLite 儲存區，請將執行檔安裝在固定路徑，並在自己的終端機執行：

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

`account add` 會在終端機提示輸入密碼，不必將密碼放入指令列引數。`account test` 是可供代理程式讀取結果的低階連線診斷，不授予其他管理權限。

受管理模式必須符合[檔案系統安全要求](/zh-tw/security/#managed-credential-storage)。POSIX 會檢查擁有者、權限和檔案身分，拒絕跟隨符號連結，並使用鎖定；Windows 要求一般磁碟機代號路徑，且所在磁碟區須為本機固定 NTFS，透過檔案控制代碼檢查重新解析點、身分和 DACL。不符合時不會退回較弱的檢查或舊版明文 TOML。全新初始化會選用受管理模式；若已有需要核對後匯入的 v1 設定，則保留原模式。`config status` 提示需要重新啟動時，請重新啟動 MCP 用戶端。SMTP、標準輸入、診斷、停用及切回舊版模式的做法請見[受管理模式的 CLI 設定](/zh-tw/configuration/#managed-cli-setup)（英文）。

## 設定 MCP 用戶端 {#configure-the-mcp-client}

將以下項目合併到用戶端設定，然後重新啟動用戶端：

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

此 JSON 適用於 [Claude Desktop](/zh-tw/clients/claude-desktop/) 及其他使用 `mcpServers` 的用戶端。[Claude Code](/zh-tw/clients/claude-code/) 和 [Codex](/zh-tw/clients/codex/) 可安裝專案外掛或直接註冊 stdio 伺服器；[OpenClaw](/zh-tw/clients/openclaw/) 有自己的註冊指令。無論使用哪種用戶端，帳號和登入憑證都應在本機管理介面或自己的終端機設定。

### Cursor {#cursor}

要套用到所有本機專案，請使用 `~/.cursor/mcp.json`；只套用到單一專案時，請使用該專案根目錄的 `.cursor/mcp.json`。若檔案已存在，將項目合併到 `mcpServers`。重新載入 Cursor 後，確認 MCP 伺服器清單中有 `mcp-email-server`。設定範圍詳見 [Cursor MCP 指南](https://cursor.com/guides/coding-agent-mcp)。

### Hermes Agent {#hermes-agent}

將伺服器加入 `~/.hermes/config.yaml` 的 `mcp_servers` 區段，再重新啟動或執行 `/reload mcp`。YAML 範例和多帳號的驗證方法請見 [Hermes Agent 設定指南](/zh-tw/clients/hermes-agent/)（英文）。

## 驗證連線 {#verify-the-connection}

1. 請用戶端列出可用的郵件帳號（`list_available_accounts`）。讀信時選擇 `can_receive=true` 的帳號，寄信前確認 `can_send=true`。若清單為空，請自行在本機完成設定；代理程式不應索取登入憑證。
2. 請用戶端列出該帳號的近期郵件（`list_emails_metadata`），確認 IMAP 可用。
3. 若已在受管理模式設定 SMTP，在請用戶端寄信前，先執行 `mcp-email-server account test ACCOUNT outgoing`。此檢查會驗證登入、以設定的主要電子郵件地址執行 `MAIL FROM`，然後重設交易，不會執行 `RCPT TO` 或 `DATA`，因此不會寄出郵件，也無法確認最終投遞。Web 管理介面沒有測試連線的按鈕或端點，請使用此 CLI 指令。
4. 真正寄信前，確認帳號已設定 SMTP、具有 `send` 權限，且目的地址符合[收件者允許清單](/zh-tw/security/#recipient-allowlist)。即使工具清單一律顯示 `send_email`，空白清單仍會阻擋寄信。

若帳號出現在清單中，但操作失敗，請核對 IMAP 或 SMTP 主機、連接埠、TLS 模式、登入名稱及密碼，並參考[疑難排解](/zh-tw/troubleshooting/)。

## 升級到 Local Email App V2 {#upgrading-to-local-email-app-v2}

PyPI 0.16.0 及更早版本的 `add_email_account` 可接收登入憑證並寫入舊版 TOML。V2 已移除此工具，沒有改名或替代的 MCP 管理工具。升級前請移除會呼叫它的提示、自動化流程及用戶端工具允許項目；升級後重新啟動用戶端，更新 `tools/list`。此後請自行在已驗證身分的本機介面或互動式 CLI 管理帳號及登入憑證。

原有 TOML 帳號在 `legacy` 模式仍可使用。若要移轉，先初始化目的地，再預覽並明確確認 `config import-legacy`，最後測試帳號並依提示重新啟動 MCP 用戶端。預覽會依舊版執行時的優先順序採用完整的環境變數帳號與原則覆寫，但不會讀取或顯示實際憑證值。只有確認套用後才會讀取。所有來源帳號類型皆受支援且匯入完整成功，才會自動切換到受管理模式；失敗或遇到不支援的類型會保留舊版模式。匯入不會變更來源 TOML 或舊版鑰匙圈項目。詳見[匯入舊版設定](/zh-tw/configuration/#import-stored-legacy-configuration)（英文）。

### 升級既有的受管理儲存區 {#upgrading-an-existing-managed-catalog}

新版第一次存取 v3 至 v8 的受管理儲存區時會升級到 v9。現有設定會保留，帳號起初只能用主要電子郵件地址寄信，無須重新輸入資料。請先停止所有使用該儲存區的舊版程序，做好一致且受到保護的備份，再一併升級 UI、CLI 和 MCP。舊版無法讀取 v9，單獨降級套件不能還原資料庫。詳見[升級到 v9](/zh-tw/configuration/#upgrading-a-managed-catalog-to-v9)（英文）。舊版 TOML 或環境變數設定不會因此自動切換到受管理模式。

如需讀取 OpenPGP/MIME 郵件，請參考[本機 PGP/MIME 解密](/zh-tw/configuration/#local-pgpmime-decryption)（英文）；此功能僅適用於信任的本機 stdio 用戶端。

## 永久安裝套件 {#install-the-package-permanently}

若不使用 `uvx`，可安裝至受管理的 Python 環境：

```bash
pip install mcp-email-server
mcp-email-server ui
```

設定 MCP 用戶端時，將 `command` 改為 `mcp-email-server`，`args` 改為 `["stdio"]`。若用戶端的 `PATH` 找不到執行檔，請使用 `which mcp-email-server` 查得的絕對路徑；Windows 改用 `where mcp-email-server`。Windows 上的儲存區和設定選擇檔應置於[通過驗證的本機固定 NTFS 目錄](/zh-tw/security/#windows-filesystem-boundary)，不能直接放在磁碟區根目錄。

## 執行官方容器映像檔 {#run-the-official-container-image}

自 1.6.2 起，Linux `amd64` 和 `arm64` 的映像檔發布在 `ghcr.io/wh1isper/mcp-email-server`；舊路徑 `ghcr.io/ai-zerolab/mcp-email-server` 已不再更新。部署時可固定版本標籤，也可用 `latest` 跟隨最新發布版本。

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

映像檔的進入點是 `mcp-email-server`，預設指令為 `stdio`。從 MCP 用戶端啟動時，使用 `docker run --rm -i` 保持標準輸入開啟，可用 `--env-file` 傳入帳號與原則。請將環境變數檔放在原始碼目錄之外、限制存取權限，且不要透過建置引數提供登入憑證。只使用環境變數的帳號不需持久化容器儲存空間。

若要在 POSIX 主機的容器中使用受管理 CLI，請掛載使用者自己的私人目錄，以相同 UID/GID 執行，並明確指定容器內的設定路徑；後續 `account` 和伺服器指令須沿用相同的身分、環境變數和掛載設定。管理介面只在容器的本機迴路接聽，即使發布 Docker 連接埠也不會讓它成為遠端管理介面。請在主機上執行 UI，或在容器中使用受管理 CLI。若需改用 Streamable HTTP，須覆寫預設指令，設定繫結位址與精確的對外 Host/Origin，並先確認[反向代理與驗證邊界](/zh-tw/transports/#reverse-proxies)（英文）。更多部署範例請見[容器與 CI](/zh-tw/guides/#containers-and-ci)（英文）。

## 不使用 UI 的設定方式 {#configure-without-the-ui}

在容器、CI 或沒有圖形介面的環境中，舊版相容模式可從伺服器程序的環境變數取得帳號。最基本的 IMAP 設定包括 `MCP_EMAIL_SERVER_ACCOUNT_NAME`、`MCP_EMAIL_SERVER_EMAIL_ADDRESS`、`MCP_EMAIL_SERVER_PASSWORD` 和 `MCP_EMAIL_SERVER_IMAP_HOST`；若要寄信，還需設定 `MCP_EMAIL_SERVER_SMTP_HOST` 及適用的權限與收件者。完整變數請見[環境變數參考](/zh-tw/configuration/#environment-variable-reference)（英文）。

優先使用用戶端、CI 或容器平台提供的機密注入機制。直接放進 MCP 用戶端 JSON 或程序環境的密碼仍為明文，不受 `credential_storage` 保護。若必須寫入設定檔，請限制檔案存取權限，並排除於版本控制與診斷輸出之外。日後如需移轉，請使用明確核對過的匯入流程。

## 接下來可以做什麼 {#next-steps}

- [設定多個帳號或進階 TLS 選項](/zh-tw/configuration/)
- [查看 MCP 工具](/zh-tw/tools/)
- [設定寄件者及收件者允許清單](/zh-tw/security/)
- [設定 HTTP 傳輸](/zh-tw/transports/)

若要使用別名寄信，請在 **帳號詳細資料 → 寄件者地址** 新增別名。比對規則與 CLI 範例請見[寄件者地址設定](/zh-tw/configuration/#sender-addresses)（英文）。
