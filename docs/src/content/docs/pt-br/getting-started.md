---
title: "Primeiros passos com o servidor de e-mail MCP"
description: "Configure contas de e-mail pela interface local ou pela CLI, conecte um cliente MCP via stdio e verifique a conexão."
---

Configure uma conta de e-mail e conecte-a ao seu cliente MCP via stdio. Para ambientes sem interface gráfica, várias contas ou opções avançadas, consulte [Configuração](/pt-br/configuration/).

## Requisitos {#requirements}

- Python 3.11 ou posterior. O código-fonte é testado no Python 3.11 ao 3.15.
- Credenciais IMAP da conta. Consulte o [guia do seu provedor](/pt-br/providers/).
- Credenciais SMTP, se a conta precisar enviar e-mails.
- Um cliente compatível com MCP.

Recomendamos o [`uv`](https://docs.astral.sh/uv/): o `uvx` executa a versão mais recente publicada no PyPI sem exigir instalação permanente.

## Configurar uma conta pela interface local {#configure-an-account-with-the-ui}

Execute no seu terminal:

```bash
uvx mcp-email-server@latest ui
```

Mantenha o terminal aberto enquanto usa a interface no navegador. O comando escuta apenas em `127.0.0.1` e abre um link de uso único. Use `--no-open` para exibir o link em um terminal interativo ou `--port PORT` para escolher a porta local. Não compartilhe o link nem as credenciais no chat ou via MCP.

Troque o idioma na barra superior sem perder alterações ainda não salvas. Selecione **Português (Brasil)** ou **Automático (navegador)**, que usa o primeiro idioma compatível nas preferências do navegador e recorre ao inglês se nenhum for compatível. Para manter a seleção manual entre execuções, use o mesmo perfil do navegador e a mesma porta com `--port PORT`. Por padrão, uma porta temporária é escolhida a cada execução.

1. Abra **Contas → Adicionar conta**. Escolha o provedor ou informe o endereço de e-mail para reconhecer um domínio conhecido. Se a empresa usa domínio próprio, selecione o provedor diretamente para aplicar os servidores dele. Consulte o **Guia de configuração** para obter a senha, a senha de app ou o código de autorização. A primeira execução prepara o armazenamento local privado. Se o aplicativo encontrar configurações anteriores, use **Importar configurações anteriores** para revisá-las antes de copiá-las.
2. Confira as sugestões em **Servidor de entrada**. Para enviar, habilite **Envio de e-mails (SMTP)** e informe a credencial desse serviço. Em **Configurações → Acesso e segurança**, adicione um destinatário permitido. Com a lista vazia, o envio fica desativado. Consulte [Configuração](/pt-br/configuration/) para ver as demais opções de permissões e anexos.
3. Salve. Para trocar uma credencial, use **Senha**. Em **Permissões e etiquetas**, você pode personalizar as permissões da conta, definir a pasta de rascunhos e editar as etiquetas IMAP. **Configurações → Diagnóstico e configuração** mostra verificações locais de contas e busca. Para testar a autenticação no provedor, use a CLI como indicado abaixo.

Catálogos gerenciados novos bloqueiam anexos de arquivos locais. Em **Configurações → Acesso e segurança → Anexar arquivos deste servidor**, selecione **Apenas diretórios permitidos** e adicione uma pasta dedicada. [Anexar arquivos deste servidor](/pt-br/security/#local-attachment-sources)

### Executar a partir de uma cópia do repositório {#version-availability}

Execute `uv sync` e depois `uv run mcp-email-server ui`. Para iniciar o servidor MCP a partir dessa mesma cópia, configure o cliente para executar `uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio`. Mantenha a interface e o processo MCP na mesma versão, principalmente quando a atualização alterar o esquema do banco de dados.

## Configurar uma conta pela CLI em modo gerenciado {#configure-an-account-with-the-managed-cli}

Instale o executável em um caminho estável e inicialize um catálogo SQLite explícito:

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

O comando solicita a senha no terminal, sem passá-la como argumento. O agente pode ler o resultado do diagnóstico `account test`, mas isso não autoriza nenhuma outra operação de gerenciamento. O modo gerenciado exige as [proteções de armazenamento da plataforma](/pt-br/security/#managed-credential-storage): no POSIX, verificação de proprietário, permissões, identidade e bloqueios sem seguir links simbólicos; no Windows, caminho com letra de unidade em NTFS local fixo, validação por identificadores de arquivo e DACLs protegidas. O modo gerenciado não recorre a TOML em texto simples nem a verificações mais fracas.

Uma instalação nova seleciona o modo gerenciado de imediato, salvo se houver configuração antiga a importar após revisão. Reinicie o cliente MCP quando `config status` indicar essa necessidade. Veja [a configuração pela CLI](/pt-br/configuration/#managed-cli-setup) para opções de SMTP, entrada padrão, diagnóstico, desativação e retorno ao modo legado.

## Configurar o cliente MCP {#configure-the-mcp-client}

Adicione a seguinte definição e reinicie o cliente:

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

Esse formato funciona no [Claude Desktop](/pt-br/clients/claude-desktop/) e em outros clientes que usam `mcpServers`. Para instalar o plugin ou configurar stdio diretamente, veja [Claude Code](/pt-br/clients/claude-code/) e [Codex](/pt-br/clients/codex/). Consulte também [Cursor](/pt-br/getting-started/#cursor), [Hermes Agent](/pt-br/getting-started/#hermes-agent) e [OpenClaw](/pt-br/clients/openclaw/). Altere contas e credenciais na interface local ou no seu próprio terminal.

### Cursor {#cursor}

Para sessões locais do Cursor, adicione a entrada a `~/.cursor/mcp.json` para todos os projetos ou a `.cursor/mcp.json` na raiz do projeto atual. Se o arquivo já existir, inclua a entrada em `mcpServers` sem substituir as demais. Reinicie o Cursor e confira se `mcp-email-server` aparece entre os servidores MCP. Veja o [guia de MCP do Cursor](https://cursor.com/guides/coding-agent-mcp) para mais detalhes sobre o escopo.

### Hermes Agent {#hermes-agent}

O [guia do Hermes Agent](/pt-br/clients/hermes-agent/) mostra como editar o YAML local, usar `/reload mcp` e trabalhar com várias contas mantendo os resultados pequenos.

## Verificar a conexão {#verify-the-connection}

Depois de reiniciar o cliente:

1. Peça que liste as contas de e-mail disponíveis. Isso chama `list_available_accounts`. Escolha uma conta com `can_receive=true` para ler e só tente enviar por uma conta com `can_send=true`. Se não houver contas, o agente deve devolver a configuração a você, sem pedir credenciais.
2. Peça que liste as mensagens recentes da conta. Isso chama `list_emails_metadata`. O cliente pode acessar as mensagens que recuperar; use apenas um cliente em que você confie.
3. Se configurou SMTP no modo gerenciado, execute `mcp-email-server account test ACCOUNT outgoing` antes de tentar enviar. O comando autentica, envia o endereço configurado em `MAIL FROM` e cancela a transação sem `RCPT TO` ou `DATA`. O sucesso desse diagnóstico não comprova a entrega de e-mail. A interface não tem um botão ou uma rota para esse teste. Antes de enviar, confirme a permissão `send` e adicione o endereço desejado à lista de destinatários permitidos. `send_email` continua visível no catálogo MCP mesmo se a conta não puder enviar.

Se a conta aparecer mas uma operação falhar, confira o servidor, a porta, o modo TLS, o nome de usuário e a credencial IMAP ou SMTP. Consulte [Solução de problemas](/pt-br/troubleshooting/).

## Atualizar para o Local Email App V2 {#upgrading-to-local-email-app-v2}

Até a versão 0.16.0 no PyPI, a ferramenta `add_email_account` aceitava credenciais via MCP e gravava a configuração em TOML. O V2 removeu essa ferramenta sem substituí-la por outra operação de gerenciamento MCP. Faça alterações de conta e de credenciais apenas pela interface local autenticada ou pela CLI interativa.

Antes de atualizar, remova chamadas a `add_email_account` dos prompts, automações e listas de ferramentas permitidas dos clientes. Depois da atualização, reinicie cada cliente para atualizar `tools/list`.

As contas TOML existentes continuam disponíveis no modo `legacy`. Para mudar de modo, inicialize o destino, revise e aplique explicitamente `config import-legacy`, teste as contas e reinicie o cliente quando solicitado. O modo legado continua selecionado durante a preparação. A troca automática só ocorre após uma importação completa e bem-sucedida, sem tipos de conta incompatíveis. A prévia incorpora a configuração legada efetiva, com contas e regras fornecidas pelo ambiente segundo a precedência do modo legado. Ela não mostra valores de credenciais: só a aplicação confirmada os lê. A importação preserva o TOML e as entradas antigas do chaveiro. Veja [como importar a configuração legada](/pt-br/configuration/#import-stored-legacy-configuration).

### Atualizar um catálogo gerenciado existente {#upgrading-an-existing-managed-catalog}

Os catálogos gerenciados v3 a v8 migram para v9 no primeiro acesso pela versão nova. A configuração existente é preservada e cada conta passa a enviar apenas pelo endereço principal até que outros endereços sejam permitidos. Encerre os processos que ainda usam a versão anterior, faça um backup privado e consistente e atualize a interface, a CLI e o servidor MCP juntos. Versões antigas não leem o esquema v9; reinstalar apenas o pacote antigo não restaura o catálogo. Veja [o procedimento de atualização do catálogo](/pt-br/configuration/#upgrading-a-managed-catalog-to-v9). Configurações legadas em TOML ou no ambiente não mudam de modo automaticamente.

Se a sua caixa de correio contém mensagens OpenPGP/MIME, consulte a [opção de descriptografia local](/pt-br/configuration/#local-pgpmime-decryption), disponível apenas via stdio.

## Instalar o pacote de forma permanente {#install-the-package-permanently}

```bash
pip install mcp-email-server
mcp-email-server ui
```

Na definição do cliente, use `"command": "mcp-email-server"` e `"args": ["stdio"]`. Se o executável não estiver no `PATH` do cliente, use o caminho absoluto indicado por `which mcp-email-server` ou, no Windows, por `where mcp-email-server`. No Windows, mantenha o catálogo e a configuração gerenciada em um diretório validado em NTFS local fixo, não na raiz da unidade nem em caminhos de rede, volumes FAT/exFAT, namespaces de dispositivos ou fluxos de dados alternativos.

## Usar a imagem oficial de contêiner {#run-the-official-container-image}

A partir da versão 1.6.2, as imagens Linux para `amd64` e `arm64` são publicadas em `ghcr.io/wh1isper/mcp-email-server`. A imagem antiga em `ghcr.io/ai-zerolab/mcp-email-server` não é mais atualizada pelo repositório atual. Use uma tag de versão se quiser controlar as atualizações.

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

A imagem usa `mcp-email-server` como ponto de entrada e `stdio` como comando padrão. No cliente, preserve a entrada padrão com `-i`:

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

Mantenha o arquivo de ambiente fora do repositório, restrinja o acesso e não passe credenciais como argumentos de build. Contas definidas apenas pelo ambiente não precisam de armazenamento persistente no contêiner. Para modo gerenciado em um host POSIX, monte um diretório privado pertencente ao usuário que executa o contêiner, use o UID e o GID desse usuário e defina um caminho explícito de configuração. Reutilize o mesmo usuário, ambiente e montagem nos comandos seguintes. Para exemplos, veja [Contêineres e CI](/pt-br/guides/#containers-and-ci).

Publicar uma porta não torna a interface de gerenciamento remota: ela escuta apenas no loopback do contêiner. Execute a interface no host ou use a CLI gerenciada no contêiner. Se precisar de Streamable HTTP, configure explicitamente o endereço de escuta e os valores externos de `Host` e `Origin`. Antes de expor a porta fora da máquina, consulte as [orientações sobre proxies e autenticação](/pt-br/transports/#reverse-proxies).

## Configurar sem a interface {#configure-without-the-ui}

Prefira a CLI gerenciada para configuração interativa sem navegador. Em contêineres, CI ou ambientes que usam a compatibilidade legada, a [referência de variáveis de ambiente](/pt-br/configuration/#environment-variable-reference) descreve `MCP_EMAIL_SERVER_ACCOUNT_NAME`, `MCP_EMAIL_SERVER_EMAIL_ADDRESS`, `MCP_EMAIL_SERVER_IMAP_HOST` e `MCP_EMAIL_SERVER_PASSWORD`. Configure `MCP_EMAIL_SERVER_SMTP_HOST` se precisar de SMTP, além das permissões e dos destinatários necessários.

Use a injeção de segredos do cliente, do CI ou da plataforma de contêineres. Uma senha literal na configuração ou no ambiente do processo fica em texto simples e `credential_storage` não a protege. Se precisar guardar um valor literal, restrinja o acesso ao arquivo e mantenha-o fora do controle de versão e da saída de diagnósticos. Para migrar uma conta do ambiente ao catálogo gerenciado, use a importação revisada; não passe a senha pelo chat nem via MCP.

## Próximos passos {#next-steps}

- [Configurar várias contas ou opções avançadas de TLS](/pt-br/configuration/).
- [Conhecer as ferramentas MCP](/pt-br/tools/).
- [Definir remetentes e destinatários permitidos](/pt-br/security/#recipient-allowlist).
- [Configurar transportes HTTP](/pt-br/transports/).

Para enviar por outro endereço que você controla, adicione-o em **Detalhes da conta → Endereços de envio**. Consulte a [configuração de endereços de envio](/pt-br/configuration/#sender-addresses) para exemplos de padrões e comandos.
