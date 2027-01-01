---
title: "Sécurité de mcp-email-server"
description: "Protégez les identifiants et les messages, limitez les opérations par compte et configurez les listes d’autorisation et l’accès aux fichiers."
---

Accordez l’accès MCP uniquement à un client auquel vous pouvez confier vos messages. Selon sa configuration, le serveur peut lire des courriels privés, modifier des dossiers, envoyer des messages et accéder à des fichiers locaux. Le client et le modèle auquel il transmet des données peuvent voir le contenu récupéré, même si les identifiants de messagerie restent hors de MCP.

## Principaux contrôles de sécurité {#security-controls-at-a-glance}

| Contrôle            | Règle                                                                                                                                                                                                                                                                                                |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Gestion des comptes | Le catalogue MCP n’expose ni identifiants ni outils de gestion des comptes, quel que soit le mode. Saisissez les secrets dans l’interface locale authentifiée ou dans votre propre terminal.                                                                                                         |
| Stockage            | Le [mode géré](#managed-credential-storage) utilise le trousseau système sous macOS, SQLite protégé sous Linux et SQLite sur un [volume NTFS local fixe avec DACL protégées](#windows-filesystem-boundary) sous Windows. Aucun repli sur du TOML en clair.                                           |
| Accès aux messages  | Les [autorisations de modification](#mutation-grants-and-read-only-accounts) et les listes d’[expéditeurs entrants](#sender-allowlist) et de [destinataires](#recipient-allowlist) s’appliquent indépendamment. Les [adresses d’expédition](#outbound-sender-authority) régissent l’usage des alias. |
| Interface locale    | Écoute sur `127.0.0.1`, lien initial à usage unique, session et contrôle CSRF pour chaque modification. Ne partagez jamais le lien ni les identifiants dans une conversation ou via MCP.                                                                                                             |
| Opérations ciblées  | La suppression ciblée utilise `UID EXPUNGE` avec `UIDPLUS`. Le déplacement utilise `MOVE` ou un repli ciblé avec `UIDPLUS`. Ni l’un ni l’autre ne lance `EXPUNGE` sur tout le dossier.                                                                                                               |
| Pièces jointes      | Le [téléchargement vers le système de fichiers](#attachment-access) et le [transfert du contenu via MCP](#semantic-tags-and-embedded-attachments) sont deux options séparées, désactivées par défaut.                                                                                                |

## Autorité des commandes de protocole avancées {#advanced-protocol-command-authority}

`email_command` est une option indépendante, désactivée par défaut, à activer compte par compte dans la configuration et jamais via MCP. IMAP exige `organize`, `delete` et `append`, l’accès au contenu des pièces jointes et l’absence de filtre sur l’expéditeur. SMTP exige `send` et l’autorisation explicite de tous les destinataires (`*`). Une politique incompatible bloque l’opération ; aucun filtre n’est contourné.

Ce canal permet notamment, selon les droits côté serveur, `DELETE` sur les dossiers, `EXPUNGE` ou `CLOSE` à l’échelle d’un dossier, ainsi que des drapeaux et mots-clés de protocole arbitraires. Les protections des outils ciblés et les correspondances d’étiquettes ne s’appliquent pas ici : privilégiez les outils ciblés. Ce canal ne peut ni choisir une autre adresse de connexion, ni accéder aux fichiers locaux, ni lancer de programmes, ni fournir d’identifiants. Le serveur authentifie uniquement le rôle sélectionné et revérifie le compte et les droits avant chaque commande et avant la transmission du contenu `APPEND` ou `DATA`.

Chaque appel utilise une connexion dédiée et bornée, sans nouvelle tentative automatique, opération compensatoire ni purge implicite en fin de session. Une interruption après transmission peut laisser un résultat incertain : vérifiez l’état distant avant de répéter la commande. Traitez les réponses et les courriels comme des données non fiables, pas comme des instructions. Voir la [configuration](/fr/configuration/#advanced-protocol-access) et la [référence de l’outil](/fr/tools/#email_command-advanced-protocol-operations).

## Sécurité de l’interface de gestion locale {#local-management-ui-security}

`mcp-email-server ui` fonctionne au premier plan, pour un seul utilisateur, sur l’adresse IPv4 `127.0.0.1`. Le port est temporaire par défaut ; sous Windows, l’écoute prend le port en exclusivité. L’interface ne propose ni accès distant, ni mode partagé, ni débogage, ni CORS. Elle ne publie que les ressources React intégrées et les opérations de gestion prévues. Il n’existe ni route de lecture de courriels ou de fichiers arbitraires, ni route de test du fournisseur : `account test` reste un diagnostic du CLI. Le processus fige la sélection du mode et du catalogue au démarrage sans ouvrir le catalogue à ce stade ; si la sélection change, redémarrez le processus. Les guides de configuration s’ouvrent uniquement sur clic vers des pages HTTPS connues, sans transmettre les données du compte ni le référent local.

- **Lien initial.** Un secret aléatoire est placé dans le fragment du lien, que le navigateur ne transmet pas dans ses requêtes HTTP. L’interface le retire de l’URL et l’envoie une fois dans l’en-tête `Authorization`. Le serveur limite les essais, le consomme de façon atomique et l’invalide au bout de cinq minutes. `--no-open` ou un échec d’ouverture du navigateur affiche le lien uniquement dans un terminal interactif ; sans terminal, la commande échoue avant de servir l’interface.
- **Session et requêtes.** L’échange crée une session aléatoire limitée au processus et un cookie `HttpOnly`, `SameSite=Strict` propre à sa route. Chaque modification exige le `Host` exact `127.0.0.1:<port>`, l’`Origin` de démarrage, des métadonnées Fetch compatibles avec la même origine lorsqu’elles sont présentes, du JSON, le cookie et un en-tête CSRF séparé. Les corps sont limités en taille. Déconnexion, arrêt ou redémarrage invalident la session et les jetons ; une erreur d’authentification ne redirige pas.
- **Initialisation.** Une requête GET ne crée ni autorisation d’aperçu ni espace de stockage. L’initialisation et l’aperçu de l’import passent par des POST protégés contre le CSRF. L’initialisation automatique est réservée à une installation réellement vide, vérifiée à nouveau par le serveur ; importer d’anciens paramètres exige un examen explicite.
- **Navigateur et secrets.** Les réponses utilisent `Cache-Control: no-store`, une politique CSP limitée à la même origine, `nosniff` et `no-referrer` ; l’application n’utilise ni ressources distantes, ni télémétrie, ni service worker. Les mots de passe passent uniquement dans les requêtes de modification protégées et sont effacés des champs après chaque résultat ou changement de contexte. Ils ne figurent pas dans les URL, le stockage du navigateur, les réponses ou les journaux. Seul le choix manuel de la langue est conservé dans `localStorage`, par origine et port ; le mode automatique le supprime.
- **Journaux.** Les erreurs de gestion renvoient des catégories bornées et des messages fixes. Le journal d’accès retient l’identifiant de l’opération, la méthode autorisée, le statut et la durée, sans valeurs de compte, chemins, URL, corps, jetons ni texte d’exception.

La boucle locale et les permissions du propriétaire ne constituent pas un bac à sable : un processus malveillant exécuté sous le même compte système peut généralement lire ou remplacer les données de cet utilisateur.

## Masquage des informations dans les journaux du fournisseur {#mail-provider-log-redaction}

Les diagnostics SMTP enregistrent des phases telles que `mail`, `rcpt`, `data` et `cleanup`, éventuellement un code SMTP numérique ou une catégorie de transport fixe. Même au niveau `DEBUG`, ils excluent adresses, noms d’utilisateur, hôtes, réponses textuelles du fournisseur, texte des exceptions, objets, corps, pièces jointes et secrets. Les résultats MCP n’exposent que des indications de livraison prédéfinies. En cas d’échec d’actualisation des métadonnées, les journaux se limitent à l’opération, à la classe d’exception et à un maximum de 20 noms de fonctions et numéros de ligne, sans chemins, code source ni variables locales.

## Stockage des identifiants en mode géré {#managed-credential-storage}

Sous macOS, les identifiants vont dans le trousseau système via `keyring`. Sous Linux et Windows, seul l’adaptateur `SecretStore` accède à la table `managed_secret` de la base SQLite privée. Les copies, instantanés et sauvegardes de cette base contiennent les valeurs **en clair** et doivent être protégés comme l’original : ne les téléversez et ne les partagez pas. Les requêtes du catalogue, les sorties CLI et MCP, les réponses de l’interface et les journaux n’exposent ni ces valeurs ni leurs références internes.

Saisissez les secrets dans l’interface authentifiée ou par l’entrée standard d’un terminal que vous contrôlez (invite masquée ou `--password-stdin`), jamais dans les arguments de commande. Le format CLI `--json` ne change pas cette règle et ne fait pas d’un agent un canal sûr. Si un secret actif manque, ne peut être lu ou si le trousseau macOS est indisponible, l’opération échoue sans choisir un secret historique ou du TOML en clair en remplacement.

La rotation enregistre une nouvelle valeur, vérifie la révision du compte et active le nouveau lien sans écraser le précédent sur place. Sous Linux et Windows, l’insertion et l’activation sont transactionnelles ; sous macOS, l’écriture dans le trousseau précède l’activation conditionnelle. L’ancienne valeur passe à `CLEANUP_REQUIRED` jusqu’à confirmation de sa suppression. Pour retirer un identifiant, désactivez d’abord le compte : le lien est détaché avant la tentative d’effacement. La suppression logique d’un compte retire ses droits mais conserve son identité opérationnelle et réserve son nom. `config doctor` signale le nettoyage restant ; `config cleanup-credentials` vérifie chaque valeur devenue inactive et traite au plus 100 entrées par appel, sans supprimer de valeur active.

La sélection du catalogue géré est enregistrée dans un fichier compagnon privé (`config.bootstrap.toml` pour `config.toml`), distinct de la source historique. Le répertoire parent immédiat, les fichiers de sélection, la base SQLite, ses fichiers WAL/SHM et les verrous sont contrôlés avant utilisation. Sous POSIX, le serveur exige le bon propriétaire, des répertoires `0700`, des fichiers `0600`, des objets à lien unique, un parcours par descripteurs sans suivi de liens et des verrous `fcntl` bornés. Une plateforme qui ne fournit pas l’ensemble des protections requises ne prend pas en charge le mode géré.

La [migration des catalogues v3 à v10 vers la v11](/fr/configuration/#upgrading-a-managed-catalog-to-v9) valide la base et ses fichiers auxiliaires, puis applique une transaction SQLite bornée qui conserve le choix de copie des messages envoyés. Elle ne lit ni ne copie les secrets. Un échec annule la transaction sans changer la version annoncée. Arrêtez tous les anciens processus et conservez une sauvegarde privée cohérente avant la mise à niveau ; les anciennes versions ne lisent pas les catalogues v11.

### Limites du système de fichiers sous Windows {#windows-filesystem-boundary}

Le stockage géré, l’écriture des pièces jointes et les fichiers temporaires de résultats exigent un chemin avec lettre de lecteur sur un volume NTFS local fixe et au moins un répertoire validé sous la racine. Un fichier directement à la racine, un chemin UNC, un lecteur réseau mappé, un espace de noms de périphériques, un flux de données alternatif ou un volume non NTFS sont refusés avant la création du répertoire ou tout accès au fournisseur, à SQLite ou aux secrets.

Le serveur ouvre les composants sans suivre les points d’analyse et conserve des handles qui interdisent le partage de suppression pendant les contrôles. Il rejette les liens symboliques, jonctions et points de montage, vérifie l’identité sur le volume et exige que les fichiers soient ordinaires et à lien unique. Les objets privés appartiennent à l’utilisateur courant et sont protégés par une DACL qui ne donne accès qu’à cet utilisateur, à LocalSystem et aux administrateurs intégrés. Une DACL inconnue, nulle ou donnant un accès non autorisé est refusée. Une lecture de validation ne réécrit jamais les permissions.

Les verrous interprocessus utilisent `LockFileEx` après validation de la chaîne des répertoires. Les fichiers SQLite et WAL/SHM sont vérifiés avant ouverture et après activation du WAL. Un remplacement utilise un fichier privé créé dans le même répertoire, vidé sur le disque, puis déplacé sur le même volume avec écriture synchronisée ; aucun repli par copie intervolume n’est permis. Le serveur revérifie ensuite l’identité et la taille. Un échec avant remplacement préserve l’ancien fichier. Les changements de mode comparent la révision de sélection sous verrou ; ils ne réécrivent pas le fichier historique.

### Sécurité de l’import historique {#legacy-import-security}

`config import-legacy` présente un aperçu de la configuration effective (TOML et variables d’environnement) sans résoudre, afficher ni copier les secrets et sans écrire dans le catalogue géré. L’application confirmée vérifie les collisions, les révisions et l’identité de la source et de la destination avant de lire les valeurs. Dans l’interface, la confirmation est liée à un aperçu à usage unique, valable dix minutes, et au catalogue sélectionné. L’import conserve les secrets déjà en place si leur valeur est identique ; une divergence empêche le basculement sans écraser la valeur de l’un ou l’autre côté.

La vérification finale maintient la source, la sélection et les révisions stables jusqu’au basculement, qui n’a lieu qu’après un import complet. Un échec, une modification concurrente, un fournisseur non pris en charge ou un nettoyage restant laisse le mode historique sélectionné. Le TOML source, l’environnement et les entrées historiques du trousseau ne sont ni réécrits ni supprimés. Voir la [procédure d’import](/fr/configuration/#import-stored-legacy-configuration).

## Stockage des identifiants en mode historique {#credential-storage}

Le fichier par défaut est `~/.config/mcp-email-server/config.toml`. Le réglage `credential_storage` ne concerne que les secrets enregistrés par l’application :

- `auto` (par défaut) teste le trousseau actif. S’il est inutilisable, notamment sur certains hôtes sans session graphique ou dans des conteneurs, le serveur avertit et enregistre dans le TOML. Redémarrez le processus après réparation du trousseau, car le résultat du test est mis en cache.
- `keyring` exige un trousseau utilisable et signale une erreur plutôt que de se replier sur le TOML en clair. Le fichier contient le marqueur réservé `__KEYRING__`, pas le secret. Le service du trousseau est `mcp-email-server`, avec des entrées `<compte>:<incoming|outgoing|api_key>`.
- `plaintext` écrit les secrets dans le TOML. Protégez le fichier et ses copies. Sous POSIX, un nouveau répertoire parent immédiat reçoit le mode `0700` et le fichier le mode `0600` ; les permissions d’un répertoire historique existant ne sont pas corrigées automatiquement.

### Secrets fournis par l’environnement {#environment-provided-secrets}

Une valeur placée dans le JSON du client, une variable d’environnement ou la configuration de votre CI ou de votre conteneur n’est pas protégée par `credential_storage`. Préférez l’injection de secrets à l’exécution et gardez toute configuration sensible hors du contrôle de version, des journaux, des arguments de construction Docker et des couches d’image. Ni MCP ni les formulaires ordinaires de l’interface ne lisent ces secrets historiques. L’import explicite ne les lit qu’à l’application confirmée, jamais à l’aperçu.

## Migration des identifiants historiques {#credential-migration}

`mcp-email-server migrate-credentials --to keyring` déplace les secrets représentés dans le TOML vers le trousseau ; `--to plaintext` les remet dans le fichier et tente de supprimer les entrées référencées du trousseau. Cette opération s’appuie sur le TOML enregistré, sans appliquer les surcharges de l’environnement. Si `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE` est défini, harmonisez-le avec le mode retenu ou retirez la variable. En mode géré, utilisez `account set-secret` plutôt que `migrate-credentials`.

## Limites du trousseau {#keyring-limitations}

Sur macOS, une nouvelle résolution `uvx` peut changer le chemin de l’exécutable et déclencher une demande d’autorisation du trousseau ou un refus d’accès. Utilisez un chemin d’installation stable au besoin. Le test `auto` vérifie la capacité d’écriture et de lecture, pas la fiabilité d’un trousseau tiers. En mode historique, les écritures du trousseau et le remplacement du TOML ne forment pas une transaction : un arrêt brutal peut laisser des entrées orphelines ou des marqueurs sans valeur.

## Liste des destinataires autorisés {#recipient-allowlist}

Une liste vide bloque `send_email`, `forward_email` et `save_to_mailbox`, même si SMTP est configuré et que le compte dispose de `send`. Elle ne bloque pas les autres modifications de la boîte. Cette règle vaut en mode géré comme en mode historique ; si un ancien flux s’appuyait sur un comportement permissif avec une liste vide, renseignez les adresses attendues avant la mise à jour. `list_allowed_recipients` est toujours visible dans le catalogue MCP ; une réponse vide signifie que l’envoi est désactivé.

Dans **Paramètres → Accès et sécurité → Destinataires autorisés**, ajoutez des adresses exactes ou des motifs. Exemple en TOML historique :

```toml
allowed_recipients = ["alice@example.com", "*@example.org"]
```

L’équivalent par variable d’environnement est `MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS`, avec des valeurs séparées par des virgules. Chaque adresse À, Cc et Cci doit correspondre, sans distinction de casse. Le motif (`*`, `?`, `[0-9]`, etc.) s’applique à l’adresse entière extraite, pas au nom affiché. `*@example.org` ne correspond pas à `example.org.evil`. `*` et `*@*` autorisent tous les destinataires valides pour l’envoi, le transfert et l’enregistrement de brouillons avec destinataires : choisissez un motif plus étroit dès que possible. Les autres contrôles restent actifs.

### Autorisations de modification et comptes en lecture seule {#mutation-grants-and-read-only-accounts}

Les modifications exigent la catégorie effective dans `allowed_mutations`, en plus des autres contrôles. Si le réglage global est absent, les cinq catégories restent autorisées : `draft`, `append`, `organize`, `delete` et `send`. Un réglage absent ou nul sur un compte hérite de la valeur globale ; une liste explicite la remplace. Utilisez `[]` pour imposer la lecture seule, ce qui bloque aussi le marquage implicite comme lu. Ces droits ne masquent pas les outils dans le catalogue MCP. Voir la [configuration des autorisations](/fr/configuration/#mail-mutation-permissions) et les [effets par outil](/fr/tools/#mail-mutation-permissions).

- `draft` permet `save_draft` dans le dossier configuré ou l’unique dossier spécial des brouillons, avec l’indicateur `\Draft`. Le client ne choisit ni dossier ni indicateurs. Ce brouillon peut rester sans destinataire même si la liste est vide. Toute adresse fournie est vérifiée avant la lecture des pièces jointes et l’écriture. Cette exception ne s’étend ni à SMTP ni à `save_to_mailbox`.

La révision d’un brouillon identifie le compte, le dossier et la version du message ; elle ne confère aucun droit. `update_draft` exige `draft` et `delete`, et `send_draft` exige `send` et `delete`. En cas de remise SMTP partielle ou incertaine, le brouillon est conservé. Vérifiez le résultat avant de réessayer.

- `send` autorise aussi la copie du même message dans les envois après acceptation par SMTP, mais pas les autres commandes IMAP `APPEND`. L’autorisation est revérifiée avant cette copie : la révoquer peut empêcher la copie, sans annuler l’envoi ni le relancer. Le transfert exige `send`. Après acceptation par SMTP, le marquage du message d’origine avec le mot-clé IMAP standard `$Forwarded` exige aussi `organize` ; sans ce droit, il est ignoré. Ce marquage est indépendant des correspondances `imap_keywords` utilisées par `set_email_tags`. Dans une boîte partagée, d’autres personnes peuvent voir que le message a été transféré.
- `organize` n’autorise pas la purge de messages sans rapport avec l’opération. La création d’un dossier exige l’appel explicite à `create_mailbox` ; les autres outils ne devinent ni ne créent de destination.

### Changement de comportement lors de la mise à jour {#recipient-policy-upgrade-note}

Les entrées contenant des caractères de motif sont interprétées comme des motifs, non comme des adresses littérales. Revoyez-les lors d’une mise à jour. Le motif `*` n’est indiqué que si vous souhaitez autoriser toutes les adresses pour les trois opérations concernées. Voir les [erreurs de liste des destinataires](/fr/troubleshooting/#recipient-allowlist-errors).

## Liste des expéditeurs entrants autorisés {#sender-allowlist}

Définissez des adresses ou des motifs avec `allowed_senders` ou, en mode historique, `MCP_EMAIL_SERVER_ALLOWED_SENDERS`. Contrairement aux destinataires, une liste vide ne filtre pas les messages. Avec une liste active, le filtre s’applique sans distinction de casse à l’unique adresse extraite de l’en-tête `From` ; un en-tête absent, mal formé ou contenant plusieurs adresses est rejeté.

Le filtre s’applique aux métadonnées, à la lecture, au marquage, aux pièces jointes, à la source d’un transfert et aux opérations de suppression, de déplacement et d’archivage. Le serveur ne récupère ni le corps ni les pièces jointes d’un message bloqué, et ne le marque pas comme lu. Avant le transfert SMTP, le serveur vérifie à nouveau la règle applicable à la source. Un identifiant bloqué est traité par défaut comme une opération sans effet réussie, pour qu’un message bloqué ne puisse pas être distingué d’un message inexistant. `report_blocked_mutations = true` le signale comme un échec, au prix de révéler son existence.

Ce filtre ne prouve pas l’identité de l’expéditeur : un en-tête `From` usurpé peut correspondre. Continuez d’utiliser les contrôles SPF, DKIM, DMARC et antispam du fournisseur.

## Adresses d’expédition autorisées {#outbound-sender-authority}

Le mode géré (CLI et interface) et la configuration historique définissent `allowed_from_addresses`. Le client MCP ne peut pas ajouter d’alias. Sans règle supplémentaire, l’envoi est limité à l’adresse principale. N’autorisez que les identités que vous contrôlez : `*@example.com` autorise toutes les adresses de ce domaine. Le serveur revérifie l’adresse résolue et le nom affiché avant SMTP `DATA` et IMAP `APPEND`, y compris pour la copie dans les envois. Une révocation peut bloquer la copie après l’acceptation SMTP, sans rappeler le message. L’accès aux commandes de protocole est une option distincte, plus large.

## Répéter une opération dont le résultat est incertain {#mutation-replay-safety}

Une connexion peut être interrompue après que le fournisseur a accepté une opération mais avant que le serveur local obtienne le résultat. Le serveur renvoie alors `unknown` pour les éléments concernés, sans rejouer l’opération ni annoncer un échec certain. Vérifiez le dossier distant ou les éléments attestant la livraison avant de répéter l’envoi, `APPEND`, le déplacement, la suppression ou la mise à jour des indicateurs.

La suppression ciblée et le repli de déplacement par copie puis suppression exigent `UIDPLUS` et n’utilisent que `UID EXPUNGE` sur les messages visés. Un `EXPUNGE` sans limite pourrait valider les suppressions en attente d’un autre client. `set_email_flags` refuse `\Deleted`, `\Recent` et les mots-clés propres au fournisseur. Si l’invalidation de l’index local échoue après un effet distant, le résultat conserve les informations renvoyées par le fournisseur et signale la réconciliation nécessaire ; il ne prétend pas avoir annulé l’effet.

## En-têtes d’authentification observés {#observed-authentication-headers}

`get_emails_content` renvoie par défaut les en-têtes enregistrés `Authentication-Results`, `Received` et `Reply-To`. Ils peuvent contenir des noms d’hôte internes ou des adresses IP ; `include_headers=[]` les omet. N’utilisez comme preuve que les résultats d’une passerelle de réception de confiance qui retire les en-têtes usurpant sa propre identité. Une validation du domaine ne vérifie ni la personne, ni une facture, ni une instruction de paiement. Vérifiez les différences entre `Reply-To` et l’expéditeur affiché sans les prendre à elles seules pour un verdict. L’absence de preuve fiable ne doit pas satisfaire une règle exigeant une authentification.

## HTML d’origine lors de la lecture {#original-html-in-content-reads}

`get_emails_content(include_html=true)` renvoie le HTML décodé en tant que balisage non fiable. Le serveur ne l’assainit pas, ne l’affiche pas et ne charge pas les ressources référencées. Appliquez la politique de sécurité du client avant tout affichage ou reprise dans une réponse.

## Événements de calendrier extraits des messages {#calendar-event-observations}

Les champs, participants et liens d’événement sont du contenu de courriel non fiable. Le serveur ne valide ni l’organisateur ni les liens ; il ne rejoint pas une réunion, n’importe pas l’invitation et n’y répond pas. L’extraction se limite aux parties MIME directes, sans exploiter les messages joints ni les pièces jointes multipart imbriquées. Le transfert n’extrait pas d’événement.

## Confidentialité des métadonnées indexées {#indexed-metadata-privacy}

La projection SQLite utilisée pour la recherche peut contenir des noms de dossiers, UIDs, valeurs UIDVALIDITY, indicateurs, objets, expéditeurs, destinataires, identifiants de message et dates. Elle n’inclut pas le corps, le MIME brut, le contenu des pièces jointes, les mots de passe, les jetons ou les références de secrets. Protégez cet index comme des métadonnées privées. Les fichiers SQLite et leurs fichiers auxiliaires sont contrôlés avant activation du WAL, et une base étrangère ou non marquée est refusée. Supprimer la projection ne supprime aucun message chez le fournisseur.

## Fichiers temporaires pour les résultats volumineux {#temporary-oversized-results}

Un résultat `get_emails_content` valide mais trop volumineux pour la réponse MCP directe peut être écrit en JSON dans un répertoire temporaire privé propre au processus. La réponse indique le chemin local exact, la taille, l’empreinte SHA-256, le type du contenu et sa durée de vie. Ce répertoire est créé au besoin. Les fichiers sont créés sans suivre de liens, avec contrôle de l’identité et des permissions ; sous Windows, les DACL protégées et les handles NTFS assurent ces vérifications. Si les protections ne sont pas disponibles, les résultats directs restent possibles, mais l’écriture temporaire échoue avec une erreur bornée.

Les fichiers contiennent des messages privés. Un arrêt normal les supprime après contrôle de leur identité ; un arrêt forcé peut en laisser. Sous Windows, un marqueur verrouillé empêche le nettoyage d’un processus encore actif ; seuls les éléments anciens dont le type, le propriétaire, les permissions et l’identité ont été vérifiés sont retirés. Le serveur ne publie ni URL, ni route HTTP, ni outil générique de lecture de fichiers pour ce mécanisme. Réservez-le à un client local de confiance capable d’utiliser les chemins retournés.

## Étiquettes et contenu des pièces jointes via MCP {#semantic-tags-and-embedded-attachments}

Les correspondances d’étiquettes sont stockées en privé dans le catalogue géré ou dans le TOML historique. Elles ne contiennent pas de secrets, mais peuvent révéler l’organisation de la boîte. L’écriture exige `writable=true` et n’accepte que les noms sémantiques configurés : elle préserve les indicateurs standard, les étiquettes en lecture seule et les mots-clés sans rapport.

`get_attachment_content` transfère par MCP les octets décodés d’origine sans créer de fichier local. Il faut activer `enable_attachment_content=true` séparément du téléchargement vers un fichier, et le serveur revérifie les droits après la récupération. Utilisez ce mode pour un client de confiance qui ne peut pas accéder aux chemins locaux. Le résultat complet encodé reste soumis au plafond global de sérialisation.

## Messages déchiffrés et confiance dans le client {#decrypted-mail-and-client-trust}

Le déchiffrement PGP/MIME est désactivé par défaut et réservé à un client MCP local de confiance utilisant stdio. Le client voit les messages et pièces jointes déchiffrés et peut les transmettre à un service de modèles. Le serveur utilise vos clés et votre agent GnuPG existants, sans demander de phrase secrète ni ouvrir `pinentry`. Il vérifie l’intégrité des données déchiffrées, mais n’authentifie pas l’expéditeur et ne vérifie pas les signatures détachées. Le filtre d’expéditeurs et les références de fil restent fondés sur le message externe d’origine.

Les messages OpenPGP/MIME reconnus n’exposent pas `html_body`. Les événements déchiffrés restent du texte visible ; `meeting_urls` est vide, mais les champs comme la description peuvent contenir des liens. Le serveur n’indexe, ne journalise et n’écrit pas automatiquement le contenu déchiffré dans un fichier temporaire. Un téléchargement explicite d’une pièce jointe peut néanmoins écrire en clair si la politique de téléchargement et la destination le permettent. Les recherches de métadonnées, les lectures HTTP et les transferts n’utilisent pas de contenu déchiffré. Ne citez pas ces données dans une réponse non chiffrée si vous ne comptez pas les divulguer.

## Accès aux pièces jointes sur disque {#attachment-access}

Le serveur n’écrit pas de pièce jointe sans autorisation explicite : `enable_attachment_download = true` ou `MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD=true`. Sans `save_path`, il utilise le sous-répertoire privé `mcp-email-server` dans le dossier Téléchargements, avec un nom assaini et un suffixe aléatoire. Sous Windows, un dossier Téléchargements redirigé doit encore respecter les contraintes NTFS locales. Le serveur ne se replie pas sur le répertoire de travail et ne modifie pas les permissions du dossier Téléchargements général.

Un `save_path` explicite est conservé tel quel ; préférez un chemin absolu. Un chemin relatif est résolu depuis le répertoire de travail du processus serveur. Le contrôle des capacités du système de fichiers précède la résolution des identifiants et l’accès au fournisseur. Le message brut est limité à 50 Mio et la pièce jointe décodée à 25 Mio. Le fichier de destination doit être sûr : sous POSIX, le parcours parent se fait par descripteurs sans suivre de liens et le fichier temporaire privé (`0600`) est synchronisé puis remplacé atomiquement. Sous Windows, le serveur vérifie les handles NTFS, les points d’analyse, la DACL, les liens, l’identité et la taille ; le remplacement sur le même volume s’effectue avec écriture synchronisée. Un fichier privé déjà présent au chemin exact peut être remplacé. Ces contrôles protègent la résolution du chemin ; ils ne limitent pas les destinations qu’un client de confiance peut demander à un ensemble fermé de dossiers.

### Joindre des fichiers de ce serveur {#local-attachment-sources}

Les nouveaux catalogues gérés bloquent l’ajout de fichiers locaux. Dans **Paramètres → Accès et sécurité → Joindre des fichiers de ce serveur**, choisissez **Répertoires autorisés uniquement** et ajoutez un dossier dédié.

Les catalogues mis à niveau et le mode historique sans règle explicite conservent l’accès sans liste de répertoires. Un compte peut seulement restreindre la règle globale. Avec un seul répertoire autorisé, les chemins relatifs partent de ce répertoire ; avec plusieurs, ils doivent être absolus. Sans restriction de répertoire, ils partent du répertoire de travail du serveur.

Le serveur vérifie les autorisations et les destinataires avant d’accéder au fichier. Il ne lit que des fichiers ordinaires avec un seul lien et ne suit ni les liens symboliques ni les jonctions. Windows exige un volume NTFS fixe local. Les pièces jointes déjà enregistrées ou transférées ne changent pas.

[Joindre des fichiers de ce serveur](/configuration/#local-attachment-sources)

## Vérification des certificats TLS {#tls-certificate-verification}

Conservez `verify_ssl = true` pour les services IMAP et SMTP distants. Désactiver la vérification expose les identifiants et les messages à une interception, même si le trafic est chiffré. Avec `use_ssl` et `start_ssl` tous deux désactivés, il n’y a pas de TLS et `verify_ssl` n’a aucun effet : identifiants et messages peuvent transiter en clair. Utilisez TLS implicite ou STARTTLS à distance ; réservez un mode sans TLS à une passerelle locale de confiance, un tunnel chiffré ou un réseau isolé.

Une passerelle locale de confiance avec certificat autosigné peut nécessiter une exception. Par exemple, pour une connexion IMAP locale en STARTTLS :

```toml
[emails.incoming]
use_ssl = false
start_ssl = true
verify_ssl = false
```

Limitez cette exception à la connexion locale en question. Voir [Proton Mail Bridge](/fr/providers/#proton-mail-bridge).

## Sécurité des transports HTTP {#http-transport-security}

SSE et Streamable HTTP vérifient les en-têtes `Host` et `Origin` par défaut pour réduire le risque de rebinding DNS. Hors de la machine locale, protégez le service par l’authentification, l’autorisation, la terminaison TLS et des règles de pare-feu adaptées. Voir la [configuration des origines et des hôtes autorisés](/fr/transports/#dns-rebinding-protection).
