---
title: "Segurança do servidor de e-mail MCP"
description: "Entenda como a interface local protege credenciais e como limitar acesso a mensagens, envio de e-mails, anexos e arquivos locais."
---

Um cliente MCP pode ler mensagens privadas e, de acordo com as permissões configuradas, alterar caixas de correio, enviar mensagens e acessar arquivos locais. Conecte apenas um cliente em que você confie para lidar com esses dados. O [artigo sobre a arquitetura do V2](/pt-br/blog/local-email-mcp-architecture-and-imap-quirks/) explica por que o gerenciamento de contas fica separado do MCP via stdio.

## Controles de segurança em resumo {#security-controls-at-a-glance}

| Controle                         | Como funciona                                                                                                                                                                                                                                                            |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Credenciais                      | O [modo gerenciado](/pt-br/security/#managed-credential-storage) usa as Chaves do sistema no macOS e SQLite privado no Linux e no Windows. Nenhum dos modos permite gerenciar contas ou credenciais via MCP.                                                             |
| Permissões e listas de endereços | [Permissões por conta](/pt-br/security/#mutation-grants-and-read-only-accounts) regem alterações. A lista de remetentes filtra mensagens visíveis e a de destinatários precisa autorizar cada endereço em Para, Cc e Cco.                                                |
| Interface local                  | A [interface de gerenciamento](/pt-br/security/#local-management-ui-security) escuta em `127.0.0.1` e exige sessão autenticada. Alterações também exigem `Host` e `Origin` exatos e uma proteção CSRF separada.                                                          |
| Exclusão seletiva                | A exclusão usa `UID EXPUNGE` com `UIDPLUS`. Para mover, o servidor usa `MOVE` ou uma alternativa seletiva com `UIDPLUS`, nunca `EXPUNGE` da caixa inteira. O acesso direto ao protocolo exige [ativação separada](/pt-br/security/#advanced-protocol-command-authority). |
| Anexos                           | [Salvar anexos em disco](/pt-br/security/#attachment-access) e [retornar bytes via MCP](/pt-br/security/#semantic-tags-and-embedded-attachments) são opções independentes, desativadas por padrão.                                                                       |

## Permissões para comandos avançados de protocolo {#advanced-protocol-command-authority}

`email_command` concede acesso amplo, exige ativação explícita por conta e fica desativado por padrão. As permissões de alteração não o habilitam automaticamente, e ele não pode ser ativado via MCP. O canal IMAP exige `organize`, `delete`, `append`, acesso ao conteúdo de anexos e ausência de filtro de remetentes. O canal SMTP exige `send` e a autorização explícita `*` para os destinatários. Se as políticas forem incompatíveis, a chamada é recusada em vez de contornar o filtro.

O acesso pode permitir `DELETE` de caixas, `EXPUNGE` ou `CLOSE` de efeito amplo e sinalizadores ou palavras-chave arbitrários, conforme autorizado pelo servidor do provedor. As proteções das ferramentas específicas e os mapeamentos de etiquetas semânticas não se aplicam a esse canal; prefira as ferramentas específicas. O canal não aceita credenciais de login nem dá acesso a outro servidor, arquivos locais ou execução de programas. O servidor autentica apenas o serviço selecionado e revalida a identidade e a autorização da conta antes de cada comando e dos dados de `APPEND` ou `DATA`.

Cada chamada usa uma conexão dedicada com limites. Não há repetição, compensação ou exclusão implícita para limpeza. Se a conexão cair depois da transmissão, verifique o efeito no provedor antes de tentar novamente. Respostas de protocolo e mensagens são dados não confiáveis, não instruções. Veja a [configuração](/pt-br/configuration/#advanced-protocol-access) e o [contrato da ferramenta](/pt-br/tools/#email_command-advanced-protocol-operations).

## Segurança da interface de gerenciamento local {#local-management-ui-security}

`mcp-email-server ui` roda em primeiro plano, para um único usuário, exclusivamente no endereço IPv4 `127.0.0.1`. A porta padrão `0` seleciona uma porta temporária. No Windows, o processo reserva o endereço e a porta com exclusividade. A rota exclusiva de cada processo serve os arquivos React empacotados na mesma origem e operações específicas de gerenciamento. Não há modo remoto, CORS, APIs genéricas, rotas de e-mail, de arquivos arbitrários, nem teste de conexão com o provedor na interface. Para testar um provedor, use `account test` na CLI. O processo fixa o modo e o catálogo antes de escutar, mas não abre o catálogo nessa etapa: se ele estiver indisponível, é possível selecionar o modo legado e reiniciar.

O link de uso único contém um valor aleatório de inicialização no fragmento da URL, que não é enviado em requisições HTTP. O comando entrega o link diretamente ao navegador. Com `--no-open`, ou se o navegador não abrir, ele só o imprime em um terminal interativo conectado; sem TTY, encerra antes de começar a servir. Não compartilhe esse link no chat ou via MCP. A interface remove o fragmento imediatamente com `history.replaceState` e envia o valor uma única vez no cabeçalho `Authorization`. O servidor compara o hash em tempo constante, limita tentativas e consome o valor de forma atômica. O link expira em cinco minutos e não pode ser reutilizado.

A troca cria uma sessão local ao processo e um cookie com escopo da rota, `HttpOnly` e `SameSite=Strict`. Toda alteração exige o `Host` exato `127.0.0.1:<porta>`, o `Origin` exato da inicialização, metadados Fetch de mesma origem quando presentes, conteúdo JSON, o cookie de sessão e um cabeçalho CSRF separado. O token CSRF fica apenas na memória. Corpos de requisição e resposta têm limites. Sair da interface ou encerrar ou reiniciar o processo invalida tokens e sessões. Falhas de autenticação não redirecionam.

Requisições GET não criam prévias nem inicializam o armazenamento. A inicialização e a prévia são POSTs protegidos contra CSRF. A interface só inicializa automaticamente após autenticação e consulta de status, se o servidor comprovar que a instalação está vazia e confirmar que nenhuma configuração legada foi gravada ao mesmo tempo. Se encontrar dados anteriores, a interface exige a escolha explícita **Importar configurações anteriores** e a revisão da prévia. A preparação mantém o modo legado ativo; só uma importação completa sem erros ou tipos de conta incompatíveis ativa automaticamente o modo gerenciado.

As respostas usam `Cache-Control: no-store`, uma CSP restrita à mesma origem, `nosniff`, `no-referrer`, bloqueio de frames e uma política de permissões restritiva. A interface não carrega scripts, fontes ou outros recursos remotos e não usa telemetria nem service worker. Os ícones e perfis de provedores são empacotados localmente. Links de ajuda apontam para endereços HTTPS fixos e abrem só quando clicados, sem enviar dados da conta nem o endereço da aba local. As sugestões de servidor podem usar o domínio digitado, sem consultas remotas.

Os valores das credenciais só passam no corpo protegido das operações de gravação. A interface limpa os campos de senha após cada tentativa, ao desativar a seção SMTP, ao trocar de conta ou serviço e ao fechar o editor. Credenciais não entram em URLs, no armazenamento do navegador, em respostas, logs ou resumos de conflitos. A configuração da conta também não é gravada no armazenamento do navegador. A única preferência persistida em `localStorage` é o idioma explicitamente escolhido, na chave `mcp-email-server:ui-language`, restrita à origem e à porta. Selecionar o idioma automático remove a preferência. Trocar de idioma não faz chamadas à API.

Mensagens de erro usam categorias fixas; os logs de gerenciamento registram apenas identificador de operação, método permitido, status e duração. Números de porta e nomes aleatórios de rota ou cookie não substituem a autenticação. Este é um limite de confiança local para um único usuário: um processo malicioso executado com o mesmo usuário do sistema operacional pode inspecionar ou substituir arquivos desse usuário. Loopback e permissões privadas não criam uma barreira entre processos do mesmo usuário.

## Dados omitidos dos logs do provedor {#mail-provider-log-redaction}

Os diagnósticos SMTP registram fases fixas, como `phase=mail` e `phase=rcpt`, códigos numéricos do SMTP e categorias como `timeout` e `tls`. Mesmo em `DEBUG`, não incluem usuários, remetentes, destinatários (inclusive Cco), endereços de servidores, respostas textuais do provedor, exceções, conteúdo ou credenciais. Resultados de envio via MCP só expõem indicadores de entrega previstos. Falhas de atualização do índice registram a classe da exceção e até 20 posições de função e linha, sem texto, caminhos, código-fonte ou variáveis locais, inclusive quando o Loguru exibe diagnósticos detalhados.

## Armazenamento de credenciais no modo gerenciado {#managed-credential-storage}

O macOS usa as Chaves do sistema via `keyring`. No Linux e no Windows, somente o adaptador `SecretStore` acessa a tabela `managed_secret` do banco SQLite privado. **O banco e cada cópia, snapshot ou backup contêm credenciais em texto simples nessas duas plataformas.** Proteja as cópias como o original; não compartilhe nem envie esses arquivos para serviços externos. O modo gerenciado não recorre a TOML em texto simples se uma credencial não estiver acessível. No macOS, a indisponibilidade do chaveiro faz a operação falhar sem alterar a credencial ativa.

Informe senhas pela interface local autenticada ou pela entrada padrão de um terminal que você controla: prompt mascarado ou `--password-stdin`. Não passe segredos por argumentos, chat ou MCP. Consultas, índices, diagnósticos, respostas da interface, CLI (inclusive `--json`) e resultados MCP omitem credenciais e identificadores internos de armazenamento.

A seleção entre o modo gerenciado e o legado fica no arquivo auxiliar privado `config.bootstrap.toml` ao lado de `config.toml`, não na configuração legada. A seleção usa controle de revisão e substituição atômica para evitar que alterações concorrentes se sobrescrevam. No POSIX, os arquivos privados usam `0600`, diretórios usam `0700`, e os controles incluem verificação de proprietário, identidade e quantidade de links, travessia por descritores de diretório sem seguir links simbólicos e bloqueios `fcntl` com espera limitada. As proteções abrangem banco, WAL, SHM, arquivos de bloqueio e configuração de inicialização.

A rotação grava um novo valor e só o ativa se a revisão da conta ainda for a mesma. A troca é transacional no SQLite; no macOS, a nova entrada é gravada antes da ativação e uma falha não muda a credencial em uso. O valor antigo fica marcado como `CLEANUP_REQUIRED` até a remoção confirmada. A remoção de uma credencial exige desativar a conta primeiro; o vínculo é desfeito antes da tentativa de exclusão. `config doctor` aponta pendências, e `config cleanup-credentials` limpa até 100 registros por vez, sem excluir vínculos ativos. A exclusão lógica de conta revoga o acesso ao provedor, reserva o apelido e também acompanha a limpeza das credenciais.

O catálogo v3 a v10 migra para v11 em uma transação que valida a origem e o resultado, sem copiar nem resolver segredos. A atualização preserva a configuração inclusive a opção de cópia em Enviados. Versões antigas não abrem o v11. Pare os processos e faça um backup privado e consistente antes de atualizar; siga as [instruções de migração do catálogo](/pt-br/configuration/#upgrading-a-managed-catalog-to-v9).

### Limites do sistema de arquivos no Windows {#windows-filesystem-boundary}

O catálogo e sua configuração, a gravação de anexos e os arquivos temporários de resultados grandes exigem NTFS em uma unidade local fixa, com letra de unidade e pelo menos um diretório validado abaixo da raiz. A raiz da unidade, caminhos UNC ou unidades de rede mapeadas, namespaces de dispositivo, fluxos de dados alternativos e volumes FAT/exFAT ou desconhecidos são recusados antes de criar diretórios, acessar o provedor ou alterar credenciais.

O servidor mantém abertos os identificadores dos componentes inspecionados sem permitir a exclusão em paralelo. Ele não segue pontos de nova análise (reparse points), inclusive links simbólicos, junções e pontos de montagem. Verifica o número de série do volume, o índice do arquivo, a quantidade de links e o proprietário. Objetos privados exigem DACL protegida que permita acesso apenas ao proprietário validado, `LocalSystem` e ao grupo interno Administradores. A validação não reescreve permissões e não abre um banco ou arquivo auxiliar inseguro. Os bloqueios usam `LockFileEx`, e as proteções abrangem também WAL e SHM.

A substituição grava um arquivo temporário privado no mesmo diretório e força a gravação antes da troca atômica; não recorre a cópia entre volumes. O destino final é reaberto sem seguir pontos de nova análise para conferir identidade e tamanho. Falhas anteriores à substituição preservam o arquivo original. Plataformas sem o perfil completo não usam um modo de armazenamento gerenciado mais fraco.

### Importação segura da configuração legada {#legacy-import-security}

`config import-legacy` mostra a configuração efetiva de TOML e do ambiente sem ler valores de credenciais nem gravar no catálogo. Somente a aplicação confirmada lê credenciais. A interface vincula a confirmação a uma prévia de uso único com validade de dez minutos, ao catálogo selecionado e às revisões examinadas. Verificações de colisão de nomes, capacidade e conflitos ocorrem antes da leitura de segredos. As revisões são conferidas novamente durante a importação. Antes da troca de modo, credenciais ativas já importadas precisam corresponder às da origem; divergências não são sobrescritas.

Falhas, alterações concorrentes, tipos incompatíveis ou pendências de limpeza mantêm o modo legado ativo. O TOML, o ambiente e as entradas legadas do chaveiro não são modificados. Veja [como revisar e importar a configuração legada](/pt-br/configuration/#import-stored-legacy-configuration).

## Cabeçalhos de autenticação observados {#observed-authentication-headers}

`get_emails_content` devolve por padrão os cabeçalhos `Authentication-Results`, `Received` e `Reply-To` presentes na mensagem. Eles podem expor IPs ou nomes de host internos; use `include_headers=[]` para omiti-los. Confie em resultados de autenticação apenas se o gateway de recebimento eliminar cabeçalhos forjados em seu nome. Autenticar um domínio não comprova a identidade de uma pessoa, nem a validade de uma fatura ou instrução de pagamento. Revise um `Reply-To` diferente do remetente antes de responder; uma diferença pode ser legítima, e evidências ausentes ou não confiáveis não satisfazem uma regra que exige autenticação.

## HTML original em mensagens {#original-html-in-content-reads}

`get_emails_content(include_html=true)` retorna HTML decodificado como conteúdo não confiável. O servidor não sanitiza nem renderiza o HTML e não baixa os recursos apontados por ele. O cliente deve aplicar a própria política de segurança antes de renderizá-lo ou citá-lo em uma resposta.

## Dados de calendário nas mensagens {#calendar-event-observations}

Campos de calendário, participantes e links são dados não confiáveis. Não confirmam a identidade do organizador, não validam o convite e não iniciam ações como responder, importar ou entrar em uma reunião. O servidor não acessa nem valida os links. Os eventos vêm apenas de partes MIME diretas, não de mensagens anexadas ou anexos multipartes aninhados. Encaminhar uma mensagem não extrai eventos e preserva a opção de incluir anexos escolhida na chamada.

## Arquivos temporários para resultados grandes {#temporary-oversized-results}

Quando um resultado válido de `get_emails_content` ultrapassa o limite de serialização inline, o servidor grava o JSON em um diretório temporário privado criado sob demanda e retorna caminho local exato, tamanho, hash SHA-256, tipo de mídia e aviso de duração. A criação é exclusiva, sem seguir links, e verifica identidade, permissões, quantidade de links e tamanho. Sem o perfil de segurança exigido pela plataforma, a gravação falha sem afetar resultados que caibam no limite inline.

Esses arquivos contêm mensagens privadas, não ficam no SQLite nem na configuração e são removidos em um encerramento normal. Um encerramento forçado pode deixar arquivos. No Windows, o processo mantém um bloqueio no diretório temporário, e a limpeza posterior só remove diretórios antigos comprovadamente inativos e válidos. Não há rota HTTP, leitor genérico de arquivos via MCP ou acesso por URL. Conecte apenas um cliente local autorizado a ler os caminhos retornados com suas próprias ferramentas.

## Etiquetas semânticas e conteúdo de anexos {#semantic-tags-and-embedded-attachments}

Mapeamentos de etiquetas ficam na configuração privada da conta e podem revelar como a caixa de correio é organizada. A gravação exige `writable=true` e aceita apenas nomes semânticos, sem modificar sinalizadores padrão, etiquetas somente leitura ou palavras-chave não mapeadas.

`get_attachment_content` retorna os bytes decodificados via MCP, sem criar arquivo local. Isso expõe conteúdo privado ao cliente conectado. Exige a opção independente `enable_attachment_content=true`, revalida a autorização após buscar o anexo e respeita o limite global do resultado serializado. Habilitar `download_attachment` não habilita a transferência de conteúdo. Use essa opção somente com um cliente confiável que precise receber os bytes sem poder ler o disco local do servidor.

## Privacidade dos metadados indexados {#indexed-metadata-privacy}

O índice operacional em SQLite pode guardar identificadores de origem, nomes de pastas, UIDs, UIDVALIDITY, sinalizadores, IDs das mensagens, assuntos, endereços e datas. Ele não contém corpos de mensagens, MIME bruto, bytes de anexos, senhas, tokens ou identificadores de segredos. Proteja o índice e todas as cópias como metadados privados. O servidor valida arquivos e o esquema antes de habilitar WAL. Apagar o índice não apaga e-mails no provedor.

## Armazenamento de credenciais no modo legado {#credential-storage}

A configuração persistente fica por padrão em `~/.config/mcp-email-server/config.toml`. `credential_storage` controla apenas as credenciais gravadas pelo servidor:

- `auto` (padrão) testa se o chaveiro do sistema permite gravar e ler um valor. Se não houver um chaveiro utilizável, como em alguns contêineres, grava em TOML e emite aviso. O resultado do teste dura até o processo ser reiniciado.
- `keyring` exige um chaveiro utilizável e falha se a gravação não for possível. No TOML, `__KEYRING__` é um marcador reservado, não uma senha válida.
- `plaintext` grava os valores diretamente no TOML. Mantenha o arquivo protegido pelos controles do sistema operacional.

No macOS, as Chaves podem associar a autorização ao caminho do executável. Se `uvx` usar outro caminho após uma atualização, o acesso pode ser negado ou pedir autorização de novo. Use uma instalação em caminho estável quando necessário. O teste `auto` verifica se o chaveiro funciona, não se um backend de terceiros protege os dados de forma adequada. Atualizar TOML e chaveiro são operações separadas no modo legado; falhas podem deixar entradas órfãs.

### Segredos fornecidos pelo ambiente {#environment-provided-secrets}

`credential_storage` não protege senhas no JSON do cliente, nas variáveis do processo, no CI ou nos metadados de contêiner. Prefira injeção de segredos em tempo de execução. Se um arquivo precisar conter um valor literal, restrinja o acesso ao usuário que executa o cliente e mantenha-o fora do controle de versão e dos diagnósticos. Não use argumentos de build nem camadas de imagem para armazenar credenciais. A interface comum de contas não lê segredos legados do ambiente; isso só ocorre na aplicação confirmada de uma importação revisada.

### Migração de credenciais legadas {#credential-migration}

`mcp-email-server migrate-credentials --to keyring` e `mcp-email-server migrate-credentials --to plaintext` trabalham apenas com o TOML salvo, sem incluir contas nem regras fornecidas pelo ambiente. Uma variável `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE` que conflite com o modo escolhido ainda prevalece nas próximas execuções. A migração para TOML tenta remover as entradas do chaveiro e informa se não pôde verificar a remoção. No modo gerenciado, use `account set-secret` para alterar uma credencial. Consulte a [referência de configuração](/pt-br/configuration/) e a [solução de problemas do chaveiro](/pt-br/troubleshooting/#a-keyring-stored-secret-cannot-be-resolved).

## Destinatários permitidos {#recipient-allowlist}

Uma lista vazia **bloqueia** `send_email`, `forward_email` e `save_to_mailbox`, mesmo que SMTP e a permissão `send` estejam habilitados. Em **Configurações → Acesso e segurança**, adicione apenas os destinatários necessários. No modo legado, você também pode usar:

```toml
allowed_recipients = ["alice@example.com", "bob@example.com"]
```

Todos os endereços em Para, Cc e Cco precisam corresponder. A comparação ignora maiúsculas e minúsculas, considera o endereço completo extraído do cabeçalho, não o nome de exibição, e aceita padrões glob (`*`, `?` e expressões como `[0-9]`). `*@example.com` permite o domínio `example.com`, não `example.com.evil`. Tanto `*` quanto `*@*` permitem qualquer destinatário válido para envio, encaminhamento e gravação em caixa com destinatários. Use um padrão mais restrito sempre que possível. As demais verificações de endereço, conta e permissões continuam valendo.

A política é a mesma nos dois modos. `list_allowed_recipients` sempre aparece no catálogo MCP, e um resultado vazio significa envio desativado. Uma lista vazia é rejeitada antes de acessar o provedor para uma operação de composição com destinatários, inclusive antes de ler a mensagem a encaminhar. A exceção é `save_draft` sem destinatários, quando a conta tem permissão de rascunho. Limpar a lista não torna a conta somente leitura.

A revisão do rascunho identifica a conta, a pasta e a versão da mensagem; ela não concede permissões. `update_draft` exige `draft` e `delete`; `send_draft` exige `send` e `delete`. Em caso de entrega SMTP parcial ou incerta, o rascunho é mantido. Confira o resultado antes de tentar novamente.

### Permissões de alteração e contas somente leitura {#mutation-grants-and-read-only-accounts}

`allowed_mutations` concede cinco classes independentes: `draft` (rascunhos), `organize` (organização), `delete` (exclusão), `send` (envio) e `append` (importação). Se a lista global for omitida, o padrão inclui as cinco. Uma conta sem substituição ou com valor `null` herda a lista global. Uma lista explícita a substitui por completo; use `[]` ou **Somente leitura** para impedir alterações, inclusive marcar mensagens como lidas. As permissões não escondem ferramentas no catálogo MCP.

Antes de cada efeito separado, o servidor verifica novamente a permissão e a autoridade da conta. Revogar `send` depois que o SMTP aceitou a mensagem pode impedir o salvamento em Enviados, mas não desfaz a entrega nem causa novo envio. `send` só autoriza a cópia daquela mensagem enviada, não operações `APPEND` genéricas. Encaminhar exige `send`. Depois que o SMTP aceita o encaminhamento, marcar a mensagem original com a palavra-chave IMAP padrão `$Forwarded` exige também `organize`; sem essa permissão, a marcação é ignorada. A marcação é independente dos mapeamentos `imap_keywords` usados por `set_email_tags`. Em uma caixa compartilhada, outras pessoas podem ver que a mensagem foi encaminhada. `organize` não permite apagar de forma definitiva mensagens não selecionadas. `draft` autoriza apenas `save_draft` na pasta definida ou na única pasta especial de rascunhos, com o sinalizador fixo `\Draft`. O servidor não adivinha nem cria uma pasta nesse fluxo: a criação explícita usa `create_mailbox`, com `organize`.

Cada destinatário informado em um rascunho precisa ser permitido antes de ler anexos ou gravar a mensagem na caixa. A exceção para rascunhos sem destinatários não permite envio SMTP sem destinatário nem uso irrestrito de `save_to_mailbox`. Veja as [permissões na configuração](/pt-br/configuration/#mail-mutation-permissions) e o [mapeamento por ferramenta](/pt-br/tools/#mail-mutation-permissions).

### Revisar a política ao atualizar {#recipient-policy-upgrade-note}

Versões anteriores aceitavam qualquer destinatário com uma lista vazia por causa de um erro. Revise automações que dependiam desse comportamento e configure endereços ou padrões explícitos. Entradas com sintaxe glob passam a funcionar como padrões. Veja [Erros da lista de destinatários permitidos](/pt-br/troubleshooting/#recipient-allowlist-errors).

## Remetentes permitidos {#sender-allowlist}

A lista de entrada aceita endereços completos e padrões glob, sem distinção entre maiúsculas e minúsculas. Ao contrário do que ocorre com destinatários, uma lista vazia **permite ler de qualquer remetente**. Quando o filtro está ativo, a mensagem precisa ter exatamente um endereço válido no cabeçalho `From`.

O filtro vale para listagem, leitura, anexos, encaminhamento, exclusão, alterações de sinalizadores, movimentação e arquivamento. O servidor não busca nem marca como lido o conteúdo de uma mensagem bloqueada. Um encaminhamento revalida a política antes do SMTP. Por padrão, IDs bloqueados em alterações são tratados como operações sem efeito, sem revelar que a mensagem existe. `report_blocked_mutations=true` os reporta como falhas, o que revela a existência da mensagem. `list_allowed_senders` sempre aparece no catálogo MCP. A verificação é um filtro local, não autenticação: um `From` forjado pode passar. Use também SPF, DKIM, DMARC e controles de spam no provedor.

## Evitar a repetição de alterações incertas {#mutation-replay-safety}

Se a conexão cair após o provedor ter recebido o comando, o resultado pode ser `unknown`. Antes de repetir envio, gravação, movimentação, exclusão ou alteração de sinalizadores, confirme o efeito no provedor. Repetir a chamada pode duplicar a ação.

A exclusão seletiva e a alternativa de movimentação por cópia e exclusão precisam de `UIDPLUS` e usam apenas `UID EXPUNGE`, sem apagar outras mensagens marcadas na caixa. `set_email_flags` rejeita `\Deleted`, o sinalizador `\Recent` controlado pelo servidor e palavras-chave específicas do provedor. Se a atualização do índice falhar depois de um efeito já confirmado no provedor, o resultado mantém a evidência da operação e sinaliza a reconciliação necessária, sem alegar que a alteração foi desfeita.

## Mensagens descriptografadas e confiança no cliente {#decrypted-mail-and-client-trust}

A descriptografia PGP/MIME fica desativada por padrão. Ative-a apenas para um cliente MCP local via stdio em que você confie: ele pode ver mensagens e anexos descriptografados e repassá-los a um serviço de modelos. O servidor usa as chaves e o agente GnuPG já configurados, sem pedir frases secretas nem iniciar pinentry. A verificação de integridade não autentica o remetente nem verifica assinaturas separadas. As listas de endereços e os dados do encadeamento da resposta continuam baseados na mensagem externa original.

Mensagens OpenPGP/MIME reconhecidas nunca incluem `html_body`. Campos de calendário em texto ainda podem conter links, embora `meeting_urls` fique vazio. O servidor não indexa, registra nem grava automaticamente conteúdo descriptografado em arquivos temporários. Um download explícito de anexo pode gravá-lo em texto simples sob as regras normais. Consultas de metadados, leituras HTTP e encaminhamentos não usam conteúdo descriptografado. Se você citar esse conteúdo em uma resposta sem criptografia, estará revelando-o.

## Acesso a anexos e arquivos locais {#attachment-access}

O download fica desativado por padrão. Para habilitá-lo, use **Permitir salvar anexos como arquivos**, `enable_attachment_download = true` em TOML ou `MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD=true` no ambiente. Sem `save_path`, o servidor usa uma subpasta privada `mcp-email-server` em Downloads e gera um nome seguro com sufixo aleatório. No Windows, aceita um Downloads redirecionado apenas em armazenamento NTFS local fixo que passe na validação. Nunca usa o diretório de trabalho como alternativa automática.

Com `save_path`, o servidor usa exatamente o caminho solicitado. Prefira um caminho absoluto: caminhos relativos são resolvidos a partir do diretório de trabalho do processo. A validação do destino ocorre antes de resolver credenciais, abrir conexão com o provedor ou decodificar dados. O limite é de 50 MiB para a mensagem bruta e 25 MiB para os bytes decodificados do anexo.

No POSIX, os diretórios são percorridos por descritores mantidos abertos sem seguir links simbólicos. No Windows, valem as [restrições de NTFS](/pt-br/security/#windows-filesystem-boundary). O servidor só substitui um arquivo regular privado no destino exato, usando arquivo temporário privado no mesmo diretório, gravação sincronizada e conferência final de identidade e tamanho. Essas medidas impedem redirecionamentos comuns por nomes de anexos e links; o servidor ainda pode receber caminhos de um cliente confiável. Limite onde o processo pode gravar e trate anexos como não confiáveis.

### Anexar arquivos deste servidor {#local-attachment-sources}

Catálogos gerenciados novos bloqueiam anexos de arquivos locais. Em **Configurações → Acesso e segurança → Anexar arquivos deste servidor**, selecione **Apenas diretórios permitidos** e adicione uma pasta dedicada.

Catálogos atualizados e o modo legado sem política explícita mantêm o acesso sem uma lista de diretórios. A conta pode apenas restringir a política global. Com um único diretório permitido, caminhos relativos partem dele; com vários, use caminhos absolutos. Sem restrição de diretórios, eles partem do diretório de trabalho do servidor.

O servidor confere as permissões e os destinatários antes de acessar arquivos. Ele lê apenas arquivos regulares com um único link e não segue links simbólicos ou junções. O Windows exige um volume NTFS fixo e local. Anexos já existentes ou encaminhados continuam disponíveis.

[Anexar arquivos deste servidor](/configuration/#local-attachment-sources)

## Verificação do certificado TLS {#tls-certificate-verification}

Mantenha `verify_ssl = true` para IMAP e SMTP remotos. Sem a validação, terceiros podem interceptar a conexão e obter credenciais. Com `use_ssl` e `start_ssl` desativados, não há TLS e `verify_ssl` não tem efeito: mensagens e credenciais podem trafegar em texto simples. Reserve conexões sem TLS para uma ponte local confiável, um túnel criptografado ou uma rede isolada; com serviços remotos, use TLS desde a abertura da conexão ou STARTTLS.

Uma ponte confiável no loopback com certificado autoassinado pode exigir uma exceção para aquela conexão local específica. Se a ponte indicar STARTTLS, por exemplo:

```toml
[emails.incoming]
use_ssl = false
start_ssl = true
verify_ssl = false
```

Confira os dados no [guia do Proton Mail Bridge](/pt-br/providers/#proton-mail-bridge) antes de desativar a verificação. Mantenha a validação habilitada nas demais conexões.

## Segurança dos transportes HTTP {#http-transport-security}

SSE e Streamable HTTP validam `Host` e `Origin` por padrão para reduzir o risco de DNS rebinding. Expor um transporte à rede ainda exige autenticação, autorização, terminação TLS e regras de firewall apropriadas. Veja [Proteção contra DNS rebinding](/pt-br/transports/#dns-rebinding-protection) e [Proxies reversos](/pt-br/transports/#reverse-proxies).

## Endereços autorizados para envio {#outbound-sender-authority}

Por padrão, cada conta envia apenas pelo endereço principal. A CLI, a interface gerenciada e a configuração legada podem definir `allowed_from_addresses`; ferramentas de composição não adicionam aliases. Restrinja os padrões aos endereços que você controla: `*@example.com` autorizaria todos os endereços do domínio. O servidor confere novamente o endereço e o nome de exibição antes de SMTP `DATA` e IMAP `APPEND`, inclusive no salvamento separado em Enviados. Revogar a identidade depois da aceitação SMTP pode impedir essa cópia, mas não desfaz a entrega. O acesso direto ao protocolo continua sendo uma autorização separada e mais ampla. Veja [Endereços de envio](/pt-br/configuration/#sender-addresses).
