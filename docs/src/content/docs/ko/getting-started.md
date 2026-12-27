---
title: "로컬 이메일 MCP 서버 시작하기"
description: "uvx와 로컬 UI로 메일 계정을 추가하고 Claude, Codex, Cursor 등에서 연결을 확인하세요. CLI, 업그레이드, Docker 설정도 안내합니다."
---

메일 계정 하나를 설정하고 MCP 클라이언트를 stdio로 연결합니다. 브라우저 없이 설정하거나 여러 계정을 관리하려면 [구성](/ko/configuration/)을 참고하세요.

## 준비물 {#requirements}

- Python 3.11 이상. 소스 트리는 Python 3.11~3.15에서 테스트합니다.
- 계정의 IMAP 인증 정보. [메일 서비스 제공업체](/ko/providers/)에서 확인하세요. 메일을 보내려면 SMTP 인증 정보도 필요합니다.
- MCP 호환 클라이언트.

[uv](https://docs.astral.sh/uv/)를 설치하면 `uvx`로 PyPI에 게시된 패키지를 별도로 설치하지 않고 실행할 수 있습니다.

## 로컬 UI에서 계정 설정하기 {#configure-an-account-with-the-ui}

```bash
uvx mcp-email-server@latest ui
```

브라우저에서 설정하는 동안 터미널을 열어 두세요. 명령은 `127.0.0.1`에서 수신 대기하며 일회용 링크를 브라우저에 엽니다. `--no-open`을 사용하면 연결된 대화형 터미널에 링크가 표시되고, `--port PORT`로 루프백 포트를 지정할 수 있습니다. 일회용 링크는 채팅에 붙여 넣지 마세요.

상단 바에서 작업 중인 내용을 잃지 않고 언어를 바꿀 수 있습니다. <strong>자동(브라우저)</strong>은 브라우저의 선호 언어 중 지원되는 첫 번째 언어를 사용하며, 없으면 영어로 표시합니다. 지원 언어는 영어, 중국어 간체·번체, 일본어, 한국어, 독일어, 프랑스어, 스페인어, 포르투갈어(브라질)입니다. 다음 실행에도 언어 선택을 유지하려면 같은 브라우저 프로필에서 `--port PORT`로 같은 포트를 사용하세요. 기본값은 실행할 때마다 임시 포트를 선택합니다.

1. **계정 → 계정 추가**에서 제공업체를 선택하거나, 이메일 주소를 입력해 알려진 도메인과 일치시키세요. 회사의 사용자 지정 주소라면 제공업체를 직접 선택해 서버 기본값을 적용하세요. **설정 가이드**에서 비밀번호, 앱 비밀번호 또는 인증 코드를 확인하고 로컬 UI에만 입력하세요. 첫 실행에서는 비공개 로컬 저장소를 준비합니다. 이전 설정이 발견되면 **이전 설정 가져오기**로 검토한 뒤 복사할 수 있습니다.
2. **수신 서버**에 제안된 값을 확인하세요. 메일을 보내려면 <strong>메일 발신(SMTP)</strong>을 활성화하고 해당 서비스의 인증 정보를 입력하세요. **설정 → 접근 및 보안 → 허용된 수신자**에 보낼 주소나 패턴을 추가하세요. 목록이 비어 있으면 발신할 수 없습니다. 계정에 `send` 권한도 필요합니다.
3. 계정을 저장하세요. 인증 정보를 바꾸려면 **비밀번호**를, 계정별 권한·임시보관함·IMAP 태그를 설정하려면 **권한 및 태그**를 사용하세요. **설정 → 진단 및 설정**은 로컬 계정과 검색 상태를 보여 줍니다. 실제 제공업체 로그인을 확인하려면 아래 CLI 진단을 사용하세요.

새 관리형 카탈로그에서는 로컬 파일 첨부가 차단됩니다. 필요한 경우 **설정 → 접근 및 보안 → 이 서버의 파일 첨부**에서 **허용된 디렉터리만**을 선택하고 전용 폴더를 추가하세요. [이 서버의 파일 첨부](/ko/security/#local-attachment-sources)

### 소스 체크아웃에서 실행하기 {#version-availability}

`uv sync`를 실행한 뒤 `uv run mcp-email-server ui`를 실행하세요. MCP 클라이언트에는 같은 체크아웃을 사용하는 `uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio`를 등록하세요. 특히 로컬 데이터베이스 스키마가 바뀌는 릴리스에서는 UI와 MCP 프로세스의 버전을 맞추세요.

## 관리 모드 CLI로 계정 설정하기 {#configure-an-account-with-the-managed-cli}

브라우저 없이 SQLite 카탈로그를 지정하려면 명령을 고정된 경로에 설치하고 직접 실행하세요.

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

계정 추가 명령은 사용자가 조작하는 터미널 입력에서 비밀번호를 받습니다. 비밀번호를 명령줄 인수에 넣지 마세요. `account test`는 에이전트도 결과를 읽을 수 있는 저수준 연결 진단이며, 다른 관리 작업을 허가하지 않습니다. `config status`가 재시작이 필요하다고 표시하면 MCP 클라이언트를 다시 시작하세요.

관리 모드는 [보안](/ko/security/#managed-credential-storage)에 설명된 소유권·경로·잠금 검사를 요구하며, Windows에서는 드라이브 문자가 있는 로컬 고정 NTFS 경로만 지원합니다. 평문 TOML이나 더 약한 파일 검사로 대체하지 않습니다. 새로 초기화하면 관리 모드가 선택되지만, 검토가 필요한 기존 v1 설정이 있으면 먼저 가져오기 절차를 진행하세요. SMTP, 표준 입력, 진단, 계정 비활성화 및 레거시 모드 복귀는 [관리 모드 CLI 설정](/ko/configuration/#managed-cli-setup)을 참고하세요.

## MCP 클라이언트 설정하기 {#configure-the-mcp-client}

`mcpServers`를 사용하는 클라이언트의 설정에 아래 항목을 추가한 뒤 클라이언트를 다시 시작하세요.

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

[Claude Desktop](/ko/clients/claude-desktop/)은 **Settings → Developer → Edit Config**에서 설정을 엽니다. 플러그인이나 직접 stdio 연결을 사용하려면 [Claude Code](/ko/clients/claude-code/) 또는 [Codex](/ko/clients/codex/) 안내를, Gateway에서 사용하려면 [OpenClaw](/ko/clients/openclaw/) 안내를 참고하세요. 계정과 인증 정보는 로컬 UI나 직접 조작하는 터미널에서만 관리하세요.

### Cursor {#cursor}

모든 프로젝트에 적용하려면 `~/.cursor/mcp.json`에, 특정 프로젝트에만 적용하려면 프로젝트 루트의 `.cursor/mcp.json`에 추가하세요. 파일이 이미 있으면 기존 `mcpServers`에 항목을 합치세요. Cursor를 다시 불러온 뒤 MCP 서버 목록에 `mcp-email-server`가 있는지 확인하세요. 설정 범위는 [Cursor MCP 설정 안내](https://cursor.com/guides/coding-agent-mcp)를 참고하세요.

### Hermes Agent {#hermes-agent}

로컬 YAML 설정, `/reload mcp` 및 여러 계정에서 결과 크기를 줄이는 방법은 [Hermes Agent에 메일 연결하기](/ko/clients/hermes-agent/)를 참고하세요.

## 연결 확인하기 {#verify-the-connection}

1. 클라이언트를 다시 시작한 뒤 이메일 계정 목록을 요청하세요. `list_available_accounts` 결과에서 `can_receive=true`인 계정을 선택하세요. 발신하려면 `can_send=true`도 확인하세요. 목록이 비어 있으면 에이전트에게 인증 정보를 주지 말고 직접 로컬 설정을 완료하세요.
2. 연결한 계정의 최근 메시지 목록을 요청하세요. 이 작업에는 `list_emails_metadata`가 사용됩니다. 클라이언트는 가져온 메일을 볼 수 있으므로 신뢰할 수 있는 클라이언트만 연결하세요.
3. 관리 모드에서 SMTP를 설정했다면 발신 전에 `mcp-email-server account test ACCOUNT outgoing`을 실행하세요. 이 명령은 인증하고 설정된 계정 이메일 주소로 `MAIL FROM`까지 실행한 후 `RCPT TO`나 `DATA` 없이 트랜잭션을 초기화합니다. 실제 발송이나 최종 배달을 검증하지 않습니다. 웹 UI에는 제공업체 연결을 테스트하는 기능이나 경로가 없습니다. 주소를 허용된 수신자 목록에 추가한 뒤 발신하세요. `send_email`이 MCP 도구 목록에 표시되더라도 SMTP 설정, `send` 권한, 수신자 허용이 모두 필요합니다.

계정이 표시되는데 작업에 실패하면 IMAP·SMTP 호스트, 포트, TLS 방식, 로그인 이름과 비밀번호를 확인하세요. [문제 해결](/ko/troubleshooting/)을 참고하세요.

## Local Email App V2로 업그레이드하기 {#upgrading-to-local-email-app-v2}

PyPI 0.16.0 이하에는 계정 인증 정보를 받아 레거시 TOML을 수정하는 `add_email_account` 도구가 있었습니다. V2에서는 이 도구를 제거했으며 다른 MCP 관리 도구로 대체하지 않았습니다. 계정과 인증 정보는 로그인된 루프백 UI 또는 사용자가 직접 조작하는 대화형 CLI에서 관리하세요. 업그레이드 전 이 도구를 호출하는 프롬프트, 자동화, 클라이언트 허용 항목을 제거하고, 업그레이드 후 모든 MCP 클라이언트를 다시 시작해 `tools/list`를 갱신하세요.

기존 TOML 계정은 `legacy` 모드에서 계속 사용할 수 있습니다. 관리 모드로 옮기려면 대상 저장소를 준비하고 `config import-legacy` 계획을 검토한 뒤 명시적으로 적용하고, 계정을 테스트하고, 필요한 경우 클라이언트를 다시 시작하세요. 준비 중에는 레거시 모드가 유지됩니다. 모든 원본 계정 유형이 지원되고 가져오기가 완전히 성공할 때만 관리 모드가 자동으로 선택됩니다. 원본 TOML과 레거시 키링 항목은 그대로 유지됩니다. 미리보기에는 레거시 런타임의 우선순위를 적용한 환경 변수 계정과 정책 변경 사항이 포함되지만, 인증 정보 값은 표시되지 않으며 확인 후 적용 단계에서만 읽습니다. [레거시 설정 가져오기](/ko/configuration/#import-stored-legacy-configuration)를 참고하세요.

### 기존 관리 카탈로그 업그레이드하기 {#upgrading-an-existing-managed-catalog}

관리 카탈로그 v3~v8은 새 버전에서 처음 열 때 v9로 마이그레이션됩니다. 기존 설정은 유지되고 모든 계정은 기본 이메일 주소로만 발신하도록 시작합니다. 계정을 다시 등록할 필요는 없습니다. 기존 프로세스를 모두 중지하고 일관된 비공개 백업을 만든 뒤 UI, CLI, MCP 서버를 함께 업그레이드하세요. 이전 런타임은 v9를 읽을 수 없으므로 패키지 버전만 낮춰서는 되돌릴 수 없습니다. [관리 카탈로그 v9 업그레이드 절차](/ko/configuration/#upgrading-a-managed-catalog-to-v9)를 참고하세요. 레거시 TOML·환경 변수 사용자는 자동으로 관리 모드로 전환되지 않습니다.

OpenPGP/MIME 메일을 사용한다면 stdio 전용 선택 기능인 [로컬 PGP/MIME 복호화](/ko/configuration/#local-pgpmime-decryption)를 참고하세요.

## 패키지 설치하기 {#install-the-package-permanently}

```bash
pip install mcp-email-server
mcp-email-server ui
```

이 경우 클라이언트에서 `command`를 `mcp-email-server`로, `args`를 `["stdio"]`로 지정하세요. 클라이언트의 `PATH`에 실행 파일이 없다면 `which mcp-email-server`(Windows에서는 `where mcp-email-server`)로 찾은 절대 경로를 사용하세요. Windows 관리 저장소는 검증된 상위 디렉터리가 있는 로컬 고정 NTFS에 두세요. 볼륨 루트, UNC 경로, 네트워크 드라이브, FAT/exFAT, 장치 네임스페이스와 대체 데이터 스트림은 지원하지 않습니다.

## 공식 컨테이너 이미지 실행하기 {#run-the-official-container-image}

릴리스 1.6.2부터 `ghcr.io/wh1isper/mcp-email-server`에 Linux `amd64`와 `arm64` 이미지를 게시합니다. 고정된 배포에는 버전 태그를, 새 릴리스를 따라가려면 `latest`를 사용하세요. 이전 `ghcr.io/ai-zerolab/mcp-email-server` 이미지는 현 저장소에서 갱신하지 않습니다.

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

이미지의 진입점은 `mcp-email-server`, 기본 명령은 `stdio`입니다. 클라이언트에서 Docker를 실행할 때는 `-i`로 표준 입력을 유지하세요.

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

환경 파일은 소스 트리 밖에 두고 접근 권한을 제한하세요. 인증 정보를 빌드 인수에 넣지 마세요. 환경 변수만 쓰는 계정은 영구 컨테이너 저장소가 필요하지 않습니다.

POSIX Docker 호스트에서 관리 모드를 사용하려면 호스트 사용자가 소유한 비공개 디렉터리를 바인드 마운트하고, 호스트 사용자의 숫자 UID·GID와 컨테이너 내 설정 경로를 지정하세요.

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

이후 `account` 및 서버 명령에도 같은 사용자·환경·마운트 인수를 사용하세요. 다른 사용자가 소유한 호스트 디렉터리는 관리 저장소 사전 검사를 통과하지 못합니다. 관리 UI는 컨테이너 루프백에만 바인딩되므로 Docker 포트를 게시해도 외부에서 열 수 없습니다. 호스트에 설치한 UI나 컨테이너 내부의 관리 CLI를 사용하세요.

Streamable HTTP를 실행하려면 명령을 `streamable-http`로 바꾸고 `MCP_HOST=0.0.0.0`과 포트를 지정하세요. `MCP_ALLOWED_HOSTS`와 `MCP_ALLOWED_ORIGINS`에는 외부 요청의 정확한 Host와 Origin을 지정하세요. 외부에 공개하기 전에 [리버스 프록시와 인증](/ko/transports/#reverse-proxies)을 확인하세요.

## UI 없이 구성하기 {#configure-without-the-ui}

컨테이너, CI 또는 헤드리스 환경에서 레거시 환경 변수로 계정을 설정할 수 있습니다. 최소 구성은 `MCP_EMAIL_SERVER_ACCOUNT_NAME`, `MCP_EMAIL_SERVER_EMAIL_ADDRESS`, `MCP_EMAIL_SERVER_PASSWORD`, `MCP_EMAIL_SERVER_IMAP_HOST`입니다. 발신 서버는 `MCP_EMAIL_SERVER_SMTP_HOST`로 지정합니다. [환경 변수 참조](/ko/configuration/#environment-variable-reference)에서 나머지 값과 적용 순서를 확인하세요.

`credential_storage`는 클라이언트 설정이나 프로세스 환경에 들어간 평문 비밀번호를 보호하지 않습니다. 플랫폼의 비밀 주입 기능을 우선 사용하세요. 값을 파일에 기록해야 한다면 파일 권한을 제한하고 버전 관리와 진단 출력에서 제외하세요. 환경 변수 계정을 관리 모드로 옮길 때는 검토 후 가져오기를 사용하세요. 인증 정보를 채팅이나 MCP 호출로 전달하지 마세요.

## 다음 단계 {#next-steps}

- [여러 계정과 고급 TLS 구성](/ko/configuration/)
- [사용할 수 있는 MCP 도구](/ko/tools/)
- [발신자와 수신자 제한](/ko/security/)
- [HTTP 전송 방식](/ko/transports/)

별칭으로 보내려면 **계정 세부 정보 → 발신 주소**에 추가하세요. 패턴과 CLI 예시는 [발신 주소](/ko/configuration/#sender-addresses)를 참고하세요.
