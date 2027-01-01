---
title: "Paramètres IMAP et SMTP par fournisseur de messagerie"
description: "Retrouvez les hôtes, les ports TLS et les identifiants requis pour Gmail, iCloud, Outlook.com, Proton Mail Bridge, QQ Mail et les autres fournisseurs."
---

Dans `mcp-email-server ui`, ouvrez **Comptes → Ajouter un compte**. L’adresse saisie peut suffire à reconnaître un domaine connu ; pour un domaine d’entreprise, sélectionnez directement le fournisseur pour reprendre ses paramètres. Ouvrez le **Guide de configuration**, puis renseignez **Mot de passe ou mot de passe d’application** avec le secret demandé par le fournisseur : mot de passe, code d’autorisation ou mot de passe réservé aux clients. Vérifiez le **Serveur de réception** et activez **Envoi (SMTP)** uniquement si nécessaire. Pour envoyer, ajoutez le destinataire dans **Paramètres → Accès et sécurité → Destinataires autorisés**.

Dans les tableaux, **TLS** chiffre la connexion dès son ouverture (certains fournisseurs l’appellent SSL/TLS) ; **STARTTLS** active TLS sur une connexion déjà établie. Laissez **Vérifier le certificat du serveur** coché pour les services publics. Même si votre adresse utilise un domaine personnalisé, reprenez les hôtes publiés par votre fournisseur plutôt que de supposer qu’il s’agit de `imap.<domaine>` et `smtp.<domaine>`.

Après l’enregistrement, remplacez `<compte>` par le nom court du compte dans `mcp-email-server account test <compte> incoming`. Si vous avez configuré SMTP, répétez la commande avec `outgoing` : elle s’authentifie sans envoyer de message. Demandez ensuite au client MCP de lister les messages récents. En cas d’échec, consultez le [dépannage](/fr/troubleshooting/). Saisissez les secrets uniquement dans l’interface locale ou à l’invite de votre terminal, jamais dans une conversation ni via MCP.

**Copies des messages envoyés.** Avec le même identifiant sur les serveurs ci-dessous, **Par défaut** évite une copie IMAP supplémentaire, sauf si un dossier est spécifié. **Toujours enregistrer** conserve les destinataires Cci (Bcc) que le fournisseur peut omettre. **Désactivé** empêche la copie même avec un dossier personnalisé.

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

Les réglages du fournisseur varient. `account test work outgoing` ne transmet pas de `DATA` et ne vérifie pas l’archivage.

## Gmail {#gmail}

Activez la validation en deux étapes sur le compte Google, puis générez un [mot de passe d’application](https://support.google.com/accounts/answer/185833) pour `mcp-email-server`. Sur Google Workspace, l’administrateur doit autoriser IMAP et ce mode d’authentification : une politique imposant OAuth seul n’est pas compatible avec cette configuration. Pour un compte Gmail personnel, il n’y a pas d’option IMAP à activer.

| Service | Hôte             | Port et sécurité        | Nom d’utilisateur                   |
| ------- | ---------------- | ----------------------- | ----------------------------------- |
| IMAP    | `imap.gmail.com` | 993 TLS                 | Adresse Gmail ou Workspace complète |
| SMTP    | `smtp.gmail.com` | 465 TLS ou 587 STARTTLS | Adresse Gmail ou Workspace complète |

Pour un domaine Workspace personnalisé, choisissez **Gmail**. Voir le [guide Gmail et les possibilités avec OAuth](/fr/providers/gmail-imap/).

## iCloud {#icloud}

Activez iCloud Mail et l’authentification à deux facteurs sur votre compte Apple. Dans **Connexion et sécurité**, générez un [mot de passe pour application](https://support.apple.com/fr-fr/102654) et utilisez-le pour les deux services. La connexion est directe et fonctionne sous Windows, macOS et Linux, sans passer par l’application Mail d’Apple.

| Service | Hôte               | Port et sécurité | Nom d’utilisateur                                                               |
| ------- | ------------------ | ---------------- | ------------------------------------------------------------------------------- |
| IMAP    | `imap.mail.me.com` | 993 TLS          | Généralement la partie avant `@` ; au besoin, essayez l’adresse iCloud complète |
| SMTP    | `smtp.mail.me.com` | 587 STARTTLS     | Adresse iCloud Mail complète                                                    |

L’adresse du compte et le nom d’utilisateur IMAP sont des champs distincts. Consultez les [paramètres serveur d’Apple](https://support.apple.com/fr-fr/102525) et le [guide iCloud Mail](/fr/providers/icloud-mail/) pour configurer des noms d’utilisateur différents.

## Yahoo {#yahoo}

Le compte Yahoo Mail doit permettre la création de mots de passe d’application. Dans les [paramètres de sécurité du compte Yahoo](https://help.yahoo.com/kb/SLN15241.html), ouvrez **Connexions externes**, créez un mot de passe d’application et utilisez-le pour IMAP et SMTP. Pour le révoquer, supprimez-le dans ces mêmes paramètres.

| Service | Hôte                  | Port et sécurité | Nom d’utilisateur      |
| ------- | --------------------- | ---------------- | ---------------------- |
| IMAP    | `imap.mail.yahoo.com` | 993 TLS          | Adresse Yahoo complète |
| SMTP    | `smtp.mail.yahoo.com` | 465 TLS          | Adresse Yahoo complète |

## Fastmail {#fastmail}

Choisissez une offre Fastmail donnant accès à IMAP et à SMTP ; l’offre Basic ne les inclut pas. Dans **Settings → Privacy & Security**, créez un mot de passe d’application avec l’accès **Mail**. Utilisez ce mot de passe pour les deux connexions et votre adresse réelle de connexion, pas un alias d’envoi. Voir le [guide Fastmail](/fr/providers/fastmail/).

| Service | Hôte                | Port et sécurité        | Nom d’utilisateur                      |
| ------- | ------------------- | ----------------------- | -------------------------------------- |
| IMAP    | `imap.fastmail.com` | 993 TLS                 | Adresse de connexion Fastmail complète |
| SMTP    | `smtp.fastmail.com` | 465 TLS ou 587 STARTTLS | Adresse de connexion Fastmail complète |

## Zoho {#zoho}

L’offre Zoho Mail et la politique de l’organisation doivent autoriser IMAP. Activez l’accès IMAP dans les paramètres **Mail Accounts** de la boîte. Si vous utilisez l’authentification à deux facteurs ou une connexion fédérée, créez un mot de passe d’application dans **Zoho Accounts → Security → App Passwords**.

| Service | Compte personnel (États-Unis) | Organisation payante avec domaine personnalisé (États-Unis) | Port et sécurité        |
| ------- | ----------------------------- | ----------------------------------------------------------- | ----------------------- |
| IMAP    | `imap.zoho.com`               | `imappro.zoho.com`                                          | 993 TLS                 |
| SMTP    | `smtp.zoho.com`               | `smtppro.zoho.com`                                          | 465 TLS ou 587 STARTTLS |

Utilisez votre adresse Zoho complète pour les deux services. Les hôtes dépendent de la région et du type de compte : reprenez ceux affichés pour votre boîte. Voir les [paramètres de Zoho](https://www.zoho.com/mail/help/imap-access.html).

## Proton Mail Bridge {#proton-mail-bridge}

Il faut une [offre Proton Mail donnant accès à Bridge](https://proton.me/mail/bridge). Lancez Bridge dans le même environnement que le serveur MCP : l’adresse `127.0.0.1` de l’hôte n’est pas celle d’un conteneur. Connectez-vous dans Bridge, sélectionnez l’adresse puis relevez le nom d’utilisateur, le mot de passe, les ports et le mode de connexion dans les détails de la boîte (**Mailbox details**). Le mot de passe Bridge est distinct de celui du compte Proton.

| Service | Hôte habituel | Port par défaut | Sécurité et nom d’utilisateur                           |
| ------- | ------------- | --------------- | ------------------------------------------------------- |
| IMAP    | `127.0.0.1`   | 1143            | TLS ou STARTTLS selon Bridge ; nom d’utilisateur Bridge |
| SMTP    | `127.0.0.1`   | 1025            | TLS ou STARTTLS selon Bridge ; nom d’utilisateur Bridge |

Le préréglage **Proton Bridge** propose STARTTLS. Les paramètres affichés dans Bridge font foi. Bridge utilise un [certificat autosigné](https://proton.me/support/bridge-ssl-connection-issue) : si la validation échoue, consultez l’[exception pour une passerelle locale de confiance](/fr/security/#tls-certificate-verification) avant de modifier la vérification. Voir le [guide Proton Mail Bridge](/fr/providers/proton-mail-bridge/).

## Outlook.com et Microsoft 365 {#outlook-microsoft-365}

Outlook.com, Hotmail, Live et Exchange Online exigent OAuth2 pour IMAP. `mcp-email-server` utilise une authentification IMAP par mot de passe et ne peut pas se connecter directement à ces boîtes. Ni un mot de passe d’application ni l’activation de SMTP AUTH dans l’organisation ne rétablit l’accès IMAP par mot de passe. Si l’administrateur fournit un service IMAP distinct qui accepte les mots de passe, utilisez ses paramètres dans la [configuration manuelle](#custom-imap-smtp), puis testez ce service.

| Boîte de messagerie             | IMAP                            | SMTP                                 | Nom d’utilisateur            |
| ------------------------------- | ------------------------------- | ------------------------------------ | ---------------------------- |
| Outlook.com, Hotmail, Live      | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | Adresse complète de la boîte |
| Microsoft 365 / Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | Adresse complète de la boîte |

Voir les [paramètres Outlook.com](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com) et la [politique d’authentification Exchange Online](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online).

## QQ Mail {#qq-mail}

Dans les paramètres du compte sur le webmail QQ, ouvrez **POP3/IMAP/SMTP** ou la rubrique d’accès des clients tiers. Activez IMAP et SMTP, puis suivez la procédure de vérification pour obtenir un code d’autorisation de client (授权码). Renseignez ce code comme mot de passe. Pour les recherches IMAP avec des caractères non ASCII, le serveur utilise automatiquement de l’UTF‑8 entre guillemets sur `imap.qq.com`. Voir le [guide QQ Mail et NetEase](/fr/providers/qq-netease-mail/).

| Service | Hôte          | Port et sécurité | Nom d’utilisateur        |
| ------- | ------------- | ---------------- | ------------------------ |
| IMAP    | `imap.qq.com` | 993 TLS          | Adresse QQ Mail complète |
| SMTP    | `smtp.qq.com` | 465 TLS          | Adresse QQ Mail complète |

## NetEase 163, 126 et Yeah Mail {#netease}

Dans **POP3/SMTP/IMAP**, dans les paramètres du webmail, activez IMAP et SMTP, puis générez un [code d’autorisation de client](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b). Utilisez-le comme mot de passe pour les deux services. Les comptes professionnels ont leurs propres paramètres.

| Domaine    | IMAP (993 TLS)  | SMTP (465 TLS)  | Nom d’utilisateur        |
| ---------- | --------------- | --------------- | ------------------------ |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | Adresse NetEase complète |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | Adresse NetEase complète |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | Adresse NetEase complète |

Le serveur envoie automatiquement une commande IMAP `ID` concise si le fournisseur l’annonce. Si la recherche par objet, expéditeur ou destinataire manque des messages connus, consultez les [limites et la configuration de la recherche locale dans les en-têtes](/fr/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search) (`MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`).

## Alibaba Mail (Aliyun) {#aliyun-mail}

L’administrateur doit autoriser les clients tiers. Dans les paramètres de sécurité du webmail, générez le mot de passe client distinct si l’organisation l’exige, et utilisez-le à la place du mot de passe du webmail. Pour un domaine d’entreprise, choisissez **Alibaba Mail**. Le tableau vaut pour la Chine continentale ; utilisez le [tableau régional d’Alibaba](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information) pour les autres régions.

| Service | Hôte (Chine continentale) | Port et sécurité | Nom d’utilisateur            |
| ------- | ------------------------- | ---------------- | ---------------------------- |
| IMAP    | `imap.qiye.aliyun.com`    | 993 TLS          | Adresse complète de la boîte |
| SMTP    | `smtp.qiye.aliyun.com`    | 465 TLS          | Adresse complète de la boîte |

Cette intégration se connecte localement par IMAP et SMTP. Le service MCP hébergé par Alibaba est une intégration distincte et utilise ses propres outils de messagerie.
**Recherche dans les en-têtes.** Dans [#355](https://github.com/Wh1isper/mcp-email-server/issues/355), `imap.qiye.aliyun.com` a répondu `BAD` à une commande IMAP `SEARCH` avec des filtres d’en-tête. Cet hôte et `imap.mxhichina.com`, [l’ancienne adresse documentée par Alibaba](https://help.aliyun.com/en/document_detail/36576.html), utilisent `local` par défaut pour filtrer l’objet, l’expéditeur et le destinataire. Les autres hôtes conservent `server`. Pour choisir explicitement `server` ou `local`, utilisez `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` ou le champ de compte hérité `imap_search_mode`.

## Tencent Exmail {#tencent-exmail}

L’administrateur doit autoriser IMAP et SMTP pour les clients tiers. Activez ces services dans les paramètres d’envoi et de réception du webmail. Si la connexion sécurisée est activée, générez un mot de passe propre au client (客户端专用密码) dans les paramètres de sécurité du compte ; sinon, utilisez l’identifiant secret indiqué par l’administrateur. Sélectionnez **Tencent Exmail** pour le domaine de l’entreprise : le préréglage **QQ Mail** correspond aux comptes personnels.

| Service | Hôte                 | Port et sécurité | Nom d’utilisateur                |
| ------- | -------------------- | ---------------- | -------------------------------- |
| IMAP    | `imap.exmail.qq.com` | 993 TLS          | Adresse professionnelle complète |
| SMTP    | `smtp.exmail.qq.com` | 465 TLS          | Adresse professionnelle complète |

## Configuration IMAP et SMTP personnalisée {#custom-imap-smtp}

Ce mode convient aussi à Namecheap Private Email (`mail.privateemail.com`), Purelymail, Migadu, Hostinger ou Titan Email, ainsi qu’à un serveur autohébergé tel que Stalwart ou Dovecot associé à un service de soumission SMTP. Reprenez les hôtes, ports, modes TLS et identifiants fournis par votre prestataire ou votre administrateur. Le service IMAP doit accepter l’authentification par mot de passe et être joignable depuis le processus MCP. Si vous comptez envoyer, le service de soumission SMTP doit être joignable lui aussi. Les noms d’utilisateur et les mots de passe peuvent différer entre IMAP et SMTP.

| Service | Hôte                        | Réglages courants       | Nom d’utilisateur                          |
| ------- | --------------------------- | ----------------------- | ------------------------------------------ |
| IMAP    | Fourni par l’administrateur | 993 TLS ou 143 STARTTLS | Identifiant IMAP fourni par le prestataire |
| SMTP    | Fourni par l’administrateur | 465 TLS ou 587 STARTTLS | Identifiant SMTP fourni par le prestataire |

Faites correspondre le nom d’hôte et le certificat au service choisi, puis testez la réception et, le cas échéant, l’envoi. Si le dossier des messages envoyés ou des brouillons pose problème, vérifiez les noms et attributs renvoyés par `list_mailboxes` et consultez le [guide des dossiers](/fr/guides/#save-messages-to-a-custom-sent-folder).

Pour [Free Custom Domain Email](https://freecustomdomain.email/#setup),
choisissez la configuration IMAP/SMTP personnalisée. Dans Freemail, ouvrez
**Mail apps**, créez un mot de passe d’application et copiez le nom du serveur
affiché. Par défaut, il s’agit de `mail.freecustomdomain.email`. Utilisez
l’adresse complète de la boîte et ce mot de passe pour IMAP sur le port 993
avec TLS. Si vous configurez l’envoi, utilisez les mêmes identifiants pour
SMTP sur le port 465 avec TLS ou le port 587 avec STARTTLS.
