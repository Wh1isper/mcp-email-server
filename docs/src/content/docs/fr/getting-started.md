---
title: "Démarrer avec mcp-email-server"
description: "Configurez un compte de messagerie dans l’interface locale ou en ligne de commande, puis connectez un client MCP et vérifiez l’accès."
---

Ce guide explique comment configurer un compte et le connecter à un client MCP via stdio. Pour gérer plusieurs comptes, travailler sans navigateur ou régler des paramètres avancés, consultez la [configuration](/fr/configuration/).

## Prérequis {#requirements}

- Python 3.11 ou ultérieur. Le projet est testé de Python 3.11 à 3.15.
- Les [identifiants IMAP de votre fournisseur](/fr/providers/) et, si vous comptez envoyer des messages, les identifiants SMTP.
- Un client compatible MCP auquel vous pouvez confier le contenu des messages qu’il récupère.

Nous recommandons [uv](https://docs.astral.sh/uv/) : `uvx` lance le paquet publié sur PyPI sans installation permanente.

## Configurer un compte dans l’interface locale {#configure-an-account-with-the-ui}

Dans votre terminal, lancez :

```bash
uvx mcp-email-server@latest ui
```

Gardez le terminal ouvert pendant que vous utilisez l’onglet. L’interface écoute sur `127.0.0.1` et s’ouvre au moyen d’un lien à usage unique. Avec `--no-open`, le lien s’affiche dans un terminal interactif ; `--port PORT` permet de choisir le port local. Ne transmettez jamais le lien ni vos identifiants dans une conversation ou un appel MCP.

Dans la barre supérieure, changez la **Langue** sans perdre les modifications en cours. **Auto (navigateur)** choisit la première langue prise en charge parmi vos préférences et utilise l’anglais à défaut. Pour conserver un choix manuel entre deux lancements, réutilisez le même profil de navigateur et le même port avec `--port PORT` ; sinon, le port est choisi à chaque lancement.

1. Ouvrez **Comptes → Ajouter un compte**. Saisissez votre adresse pour détecter un domaine connu ou sélectionnez le fournisseur vous-même, notamment pour un domaine d’entreprise. Le **Guide de configuration** indique quel mot de passe, mot de passe d’application ou code d’autorisation utiliser. Au premier lancement, l’application prépare un stockage local privé. Si des paramètres antérieurs sont détectés, choisissez **Importer les anciens paramètres** pour les examiner avant de les copier.
2. Vérifiez le **Serveur de réception**. Activez **Envoi (SMTP)** seulement si ce compte doit envoyer des messages, puis renseignez les identifiants SMTP. Ajoutez les adresses nécessaires dans **Paramètres → Accès et sécurité → Destinataires autorisés** : une liste vide bloque l’envoi, même si SMTP est configuré et que le compte dispose de l’autorisation `send`.
3. Enregistrez. La rubrique **Mot de passe** permet de remplacer un secret ; **Autorisations et étiquettes** permet de régler les droits du compte, de définir un dossier de brouillons ou de modifier les étiquettes IMAP. **Paramètres → Diagnostic et configuration** affiche l’état local des comptes et de la recherche. Pour tester la connexion au fournisseur, utilisez `account test` dans le terminal.

Les nouveaux catalogues gérés bloquent l’ajout de fichiers locaux. Dans **Paramètres → Accès et sécurité → Joindre des fichiers de ce serveur**, choisissez **Répertoires autorisés uniquement** et ajoutez un dossier dédié. [Joindre des fichiers de ce serveur](/fr/security/#local-attachment-sources)

### Lancer depuis une copie du dépôt {#version-availability}

Exécutez `uv sync`, puis `uv run mcp-email-server ui`. Configurez le client MCP pour lancer cette même copie avec `uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio`. Utilisez la même version pour l’interface et le processus MCP, surtout lorsqu’une mise à jour migre le schéma de la base locale.

## Configurer un compte en ligne de commande (mode géré) {#configure-an-account-with-the-managed-cli}

Installez la commande à un emplacement stable, puis créez le catalogue SQLite et testez la réception :

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

Saisissez le mot de passe vous-même à l’invite masquée : il ne passe pas par les arguments de la commande. `account test` est un diagnostic de connexion de bas niveau que l’agent peut lire ; il ne l’autorise pas à modifier les comptes. Le mode géré exige [les protections de stockage de la plateforme](/fr/security/#managed-credential-storage) et ne se replie ni sur un fichier TOML en clair ni sur des vérifications plus faibles. Il est sélectionné dès l’initialisation d’une installation neuve ; une configuration antérieure doit d’abord faire l’objet d’un import vérifié. Si `config status` le demande, redémarrez le client MCP. Voir la [configuration du CLI géré](/fr/configuration/#managed-cli-setup) pour SMTP, la saisie par stdin, les diagnostics et le retour au mode historique.

## Configurer le client MCP {#configure-the-mcp-client}

Dans Claude Desktop (**Settings → Developer → Edit Config**) ou un autre client utilisant `mcpServers`, ajoutez cette entrée à la configuration existante, puis redémarrez le client :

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

Si le client ne trouve pas `uvx`, indiquez son chemin absolu. Consultez les guides de [Claude Desktop](/fr/clients/claude-desktop/), [Claude Code](/fr/clients/claude-code/), [Codex](/fr/clients/codex/) ou [OpenClaw](/fr/clients/openclaw/) pour les variantes de configuration. Que vous utilisiez une connexion directe ou le [module d’extension du projet](/fr/guides/#optional-codex-and-claude-code-plugin), gérez les comptes et les identifiants dans votre interface locale ou votre terminal.

### Cursor {#cursor}

Ajoutez l’entrée JSON à `~/.cursor/mcp.json` pour tous les projets ou à `.cursor/mcp.json` à la racine du projet pour ce projet uniquement. Fusionnez-la avec `mcpServers` si le fichier existe déjà. Relancez Cursor et vérifiez que `mcp-email-server` figure dans la liste des serveurs MCP.

### Hermes Agent {#hermes-agent}

Ajoutez le serveur à la section `mcp_servers` de `~/.hermes/config.yaml`, puis redémarrez Hermes Agent ou utilisez `/reload mcp`. Le [guide Hermes Agent](/fr/clients/hermes-agent/) fournit la configuration YAML et des exemples de requêtes courtes pour plusieurs comptes.

## Vérifier la connexion {#verify-the-connection}

1. Demandez au client de lister vos comptes (`list_available_accounts`). Choisissez un compte avec `can_receive=true` pour lire les messages et vérifiez `can_send=true` avant un envoi. Si la liste est vide, poursuivez la configuration dans l’interface locale ou dans le terminal ; le client ne doit pas vous demander d’identifiant secret.
2. Demandez les messages récents du compte (`list_emails_metadata`). Si le compte apparaît mais que la lecture échoue, vérifiez l’hôte, le port, le mode TLS, le nom d’utilisateur et le mot de passe. Consultez le [dépannage](/fr/troubleshooting/).
3. Pour SMTP en mode géré, lancez `mcp-email-server account test ACCOUNT outgoing`. Le diagnostic s’authentifie, transmet l’adresse du compte dans `MAIL FROM`, puis réinitialise la transaction sans `RCPT TO` ni `DATA`. Il n’envoie aucun message et ne prouve pas qu’un envoi arrivera à destination. Ce test existe dans le CLI, pas dans l’interface web. Avant un vrai envoi, vérifiez l’autorisation `send` et ajoutez le destinataire à la liste des adresses autorisées. La présence de `send_email` dans le catalogue MCP ne garantit pas que l’envoi soit permis.

## Passer à Local Email App V2 {#upgrading-to-local-email-app-v2}

Le paquet PyPI 0.16.0 et les versions antérieures exposaient `add_email_account`, un outil MCP qui acceptait des identifiants et écrivait dans la configuration TOML historique. V2 le supprime sans le remplacer par un autre outil de gestion MCP. Retirez ses appels de vos consignes, automatisations et listes d’autorisation, puis redémarrez chaque client pour actualiser `tools/list`.

Les comptes TOML restent disponibles en mode `legacy`. Pour passer au mode géré, initialisez la destination, examinez l’aperçu de `config import-legacy`, confirmez l’application, puis testez les comptes et redémarrez le client si nécessaire. L’aperçu tient compte de la configuration effective, y compris les comptes complets et les règles provenant des variables d’environnement, sans lire les valeurs secrètes. Le serveur ne les lit qu’après confirmation de l’import. Une préparation, un échec ou un fournisseur non pris en charge laisse le mode historique actif ; seul un import complet et réussi bascule automatiquement en mode géré. L’import ne modifie ni le TOML source ni ses entrées de trousseau. Voir [l’import de la configuration historique](/fr/configuration/#import-stored-legacy-configuration).

### Mettre à jour un catalogue géré {#upgrading-an-existing-managed-catalog}

Au premier accès de la nouvelle application, les catalogues v3 à v8 migrent vers la v9. Les paramètres sont conservés et seule l’adresse principale de chaque compte est autorisée à l’envoi par défaut. Arrêtez les anciens processus, gardez une sauvegarde privée et cohérente, puis mettez à jour l’interface, le CLI et le serveur MCP ensemble. Un ancien exécutable ne lit pas la v9 : rétrograder le paquet ne restaure pas le catalogue. Les installations historiques TOML ou par variables d’environnement ne basculent pas automatiquement. Voir la [procédure de migration vers la v9](/fr/configuration/#upgrading-a-managed-catalog-to-v9).

Si vos messages utilisent OpenPGP/MIME, consultez le [déchiffrement local PGP/MIME](/fr/configuration/#local-pgpmime-decryption), facultatif et réservé à stdio.

## Installer le paquet durablement {#install-the-package-permanently}

Dans un environnement Python dédié :

```bash
pip install mcp-email-server
mcp-email-server ui
```

Dans la définition du serveur MCP, utilisez `"command": "mcp-email-server"` et `"args": ["stdio"]`. Si l’exécutable n’est pas dans le `PATH` du client, utilisez le chemin absolu fourni par `which mcp-email-server` (ou `where mcp-email-server` sous Windows). Sous Windows, le catalogue et la configuration gérés doivent résider dans un répertoire validé sur un volume NTFS local fixe ; ni la racine du volume, ni les chemins réseau, les espaces de noms de périphériques ou les flux de données alternatifs ne sont pris en charge.

## Utiliser l’image officielle du conteneur {#run-the-official-container-image}

Depuis la version 1.6.2, les images Linux `amd64` et `arm64` sont publiées sous `ghcr.io/wh1isper/mcp-email-server`. L’ancienne adresse sous `ai-zerolab` n’est plus mise à jour. Épinglez une version pour un déploiement reproductible. L’image lance `mcp-email-server` et utilise `stdio` par défaut : gardez stdin ouvert avec `-i` dans la configuration du client.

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

Conservez le fichier d’environnement hors du dépôt, avec des droits d’accès restreints. Un compte fourni uniquement par l’environnement ne demande pas de stockage persistant. Pour utiliser le mode géré sur un hôte Docker POSIX, montez un répertoire privé et lancez le conteneur sous les UID et GID de son propriétaire :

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

Gardez la même identité, les mêmes variables et le même montage pour les commandes `account` et le serveur. L’interface reste liée à la boucle locale du conteneur ; publier son port ne la rend pas accessible à distance. Lancez l’interface sur l’hôte ou utilisez le CLI géré dans le conteneur. Si vous utilisez Streamable HTTP, configurez l’adresse d’écoute et les valeurs exactes de `Host` et `Origin`, puis appliquez les [mesures d’authentification et de sécurité du proxy](/fr/transports/#reverse-proxies) avant toute exposition hors de la machine.

## Configurer sans interface {#configure-without-the-ui}

Pour un conteneur, une CI ou un système sans navigateur, utilisez le CLI géré ou, en mode historique, les [variables d’environnement](/fr/configuration/#environment-variable-reference). Un compte IMAP minimal utilise `MCP_EMAIL_SERVER_ACCOUNT_NAME`, `MCP_EMAIL_SERVER_EMAIL_ADDRESS`, `MCP_EMAIL_SERVER_IMAP_HOST` et `MCP_EMAIL_SERVER_PASSWORD`. Ajoutez la configuration SMTP, dont `MCP_EMAIL_SERVER_SMTP_HOST`, si le compte doit envoyer.

Injectez les secrets au lancement via le mécanisme de votre client, de la CI ou de la plateforme de conteneurs. `credential_storage` ne protège pas une valeur placée dans le JSON du client ou dans l’environnement du processus. Si vous devez conserver une valeur dans un fichier, limitez ses permissions et excluez-le du contrôle de version et des diagnostics. N’utilisez jamais la conversation ni MCP pour transmettre ces secrets, et ne les passez pas en arguments de construction Docker.

## Étapes suivantes {#next-steps}

- [Gérer plusieurs comptes et les réglages TLS](/fr/configuration/)
- [Consulter les outils MCP](/fr/tools/)
- [Limiter les expéditeurs et les destinataires](/fr/security/)
- [Choisir un transport](/fr/transports/)

Pour envoyer depuis un alias, ajoutez-le dans **Détails du compte → Adresses d’expédition**. Voir les [adresses d’expédition](/fr/configuration/#sender-addresses) pour les motifs et les exemples CLI.
