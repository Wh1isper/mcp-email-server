---
title: "E-Mail-Anbieter: IMAP, SMTP und Zugangsdaten"
description: "Servernamen, Ports, TLS-Modi und Anmeldedaten für Gmail, iCloud, Yahoo, Fastmail, Zoho, Proton Mail Bridge und weitere Anbieter."
---

Mit `mcp-email-server` können Claude Desktop, Claude Code und andere MCP-Clients auf Ihre vorhandenen E-Mail-Konten zugreifen. Der lokale Server liest Gmail und andere Postfächer per IMAP. Sie können mehrere Konten getrennt verwalten und SMTP ausgeschaltet lassen, solange Sie keine E-Mails versenden möchten. Siehe [Erste Schritte](/de/getting-started/) und [Sicherheit und Berechtigungen](/de/security/).

Öffnen Sie `mcp-email-server ui` und wählen Sie **Konten → Konto hinzufügen**. Wählen Sie Ihren Anbieter oder geben Sie Ihre E-Mail-Adresse ein, um den Anbieter anhand einer bekannten Domain zu erkennen. Bei einer Firmenadresse mit eigener Domain wählen Sie den Anbieter direkt, damit die passenden Servervorgaben übernommen werden. Die **Einrichtungsanleitung** erklärt, wie Sie das Passwort, App-Passwort oder den für den Mailclient vorgesehenen Autorisierungscode erhalten. Geben Sie den Wert unter **Passwort oder App-Passwort** ein. Prüfen Sie den **Posteingangsserver**. Für den Versand aktivieren Sie **Postausgang (SMTP)** und ergänzen unter **Einstellungen → Zugriff und Sicherheit** einen zulässigen Empfänger.

In den Tabellen bedeutet **TLS**, dass die Verbindung von Anfang an verschlüsselt ist (bei manchen Anbietern „SSL/TLS“). **STARTTLS** schaltet eine bereits aufgebaute Verbindung auf TLS um. Lassen Sie bei öffentlichen Mailservern **Serverzertifikat prüfen** aktiviert. Auch für eigene Domains gelten die vom Anbieter veröffentlichten Hostnamen; `imap.<domain>` und `smtp.<domain>` sind keine allgemeinen Vorgaben.

Führen Sie nach dem Speichern `mcp-email-server account test <account> incoming` aus und ersetzen Sie `<account>` durch das Kontokürzel. Wenn Sie SMTP eingerichtet haben, prüfen Sie auch `outgoing`; die Prüfung meldet sich beim Anbieter an, ohne eine Nachricht zu versenden. Lassen Sie danach Ihren MCP-Client aktuelle Nachrichten auflisten. Bei Problemen mit TLS oder der Anmeldung hilft die [Fehlerbehebung](/de/troubleshooting/). Geben Sie Zugangsdaten nur lokal in der Weboberfläche oder am eigenen Terminal ein, nie im Chat oder über MCP.

**Kopien gesendeter Nachrichten.** Bei gleichem Anmeldenamen speichert **Standard** auf den folgenden Servern keine zweite IMAP-Kopie. Ein eigener Ordner aktiviert das Speichern. **Immer speichern** behält Bcc-Empfänger bei, die beim Anbieter fehlen können. **Aus** verhindert die App-Kopie auch mit eigenem Ordner.

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

Die Einstellungen des Anbieters variieren. `account test work outgoing` sendet kein `DATA` und prüft die Ablage nicht.

## Gmail {#gmail}

Sie benötigen ein Google-Konto mit Bestätigung in zwei Schritten und Zugriff auf App-Passwörter. In privaten Gmail-Konten gibt es keinen separaten Schalter für IMAP. Bei Google Workspace gelten die IMAP- und Anmelderichtlinien Ihrer Organisation. Wählen Sie auch für eine eigene Workspace-Domain die Vorlage **Gmail**.

Erstellen Sie in Ihrem Google-Konto unter [App-Passwörter](https://support.google.com/accounts/answer/185833) ein Passwort für `mcp-email-server` und verwenden Sie es für IMAP und SMTP. Fehlt die Option, wenden Sie sich bei Workspace an die Administration. Bei einer reinen OAuth-Richtlinie funktioniert diese passwortbasierte Einrichtung nicht.

| Dienst | Host             | Port und Verschlüsselung  | Anmeldename                                |
| ------ | ---------------- | ------------------------- | ------------------------------------------ |
| IMAP   | `imap.gmail.com` | 993 TLS                   | Vollständige Gmail- oder Workspace-Adresse |
| SMTP   | `smtp.gmail.com` | 465 TLS oder 587 STARTTLS | Vollständige Gmail- oder Workspace-Adresse |

Der [Gmail-Leitfaden (Englisch)](/providers/gmail-imap/) zeigt, wie Sie mehrere Gmail-Konten per IMAP anbinden und wann stattdessen OAuth nötig ist. Richten Sie anschließend den Client ein: [Claude Desktop (Englisch)](/clients/claude-desktop/) oder [Claude Code (Englisch)](/clients/claude-code/).

## iCloud {#icloud}

Vorausgesetzt sind iCloud Mail und die Zwei-Faktor-Authentifizierung für Ihren Apple Account. Erstellen Sie unter **Anmeldung und Sicherheit → App-spezifische Passwörter** ein [app-spezifisches Passwort](https://support.apple.com/en-us/102654) für beide Verbindungen.

| Dienst | Host               | Port und Verschlüsselung | Anmeldename                                                        |
| ------ | ------------------ | ------------------------ | ------------------------------------------------------------------ |
| IMAP   | `imap.mail.me.com` | 993 TLS                  | Meist der Teil vor `@`; bei Bedarf die vollständige iCloud-Adresse |
| SMTP   | `smtp.mail.me.com` | 587 STARTTLS             | Vollständige iCloud-Mail-Adresse                                   |

E-Mail-Adresse und Anmeldename sind getrennte Felder. Der [iCloud-Leitfaden](/de/providers/icloud-mail/) zeigt, wie Sie unterschiedliche IMAP- und SMTP-Anmeldenamen eintragen. Der direkte Zugriff per IMAP/SMTP funktioniert unter Windows, macOS und Linux; eine AppleScript-Anbindung an `Mail.app` setzt dagegen macOS und die App voraus.

## Yahoo {#yahoo}

Ihr Yahoo-Mail-Konto muss App-Passwörter erlauben. Öffnen Sie in den Kontosicherheitseinstellungen **Externe Verbindungen** und [erstellen Sie ein App-Passwort](https://help.yahoo.com/kb/SLN15241.html) für beide Dienste. Zum Widerruf löschen Sie es dort wieder.

| Dienst | Host                  | Port und Verschlüsselung | Anmeldename                |
| ------ | --------------------- | ------------------------ | -------------------------- |
| IMAP   | `imap.mail.yahoo.com` | 993 TLS                  | Vollständige Yahoo-Adresse |
| SMTP   | `smtp.mail.yahoo.com` | 465 TLS                  | Vollständige Yahoo-Adresse |

## Fastmail {#fastmail}

Sie benötigen einen Tarif mit IMAP- und SMTP-Zugriff; Basic-Tarife enthalten diese Protokolle nicht. Erstellen Sie in Fastmail unter **Settings → Privacy & Security** ein App-Passwort mit **Mail**-Zugriff für beide Dienste.

| Dienst | Host                | Port und Verschlüsselung  | Anmeldename                          |
| ------ | ------------------- | ------------------------- | ------------------------------------ |
| IMAP   | `imap.fastmail.com` | 993 TLS                   | Vollständige Fastmail-Anmeldeadresse |
| SMTP   | `smtp.fastmail.com` | 465 TLS oder 587 STARTTLS | Vollständige Fastmail-Anmeldeadresse |

Melden Sie sich mit Ihrer tatsächlichen Kontoadresse an, nicht mit einem Versandalias. Details zu Tarifen und Aliasen stehen im [Fastmail-Leitfaden](/de/providers/fastmail/).

## Zoho {#zoho}

Ihr Tarif und die Richtlinien Ihrer Organisation müssen IMAP erlauben. Aktivieren Sie IMAP in den Postfacheinstellungen unter **Mail Accounts**. Wenn Sie Zwei-Faktor-Authentifizierung oder eine Anmeldung über einen externen Identitätsanbieter nutzen, erstellen Sie unter **Zoho Accounts → Security → App Passwords** ein App-Passwort.

| Dienst | Privatkonto (US-Rechenzentrum) | Bezahltes Organisationskonto mit eigener Domain (US-Rechenzentrum) | Port und Verschlüsselung  |
| ------ | ------------------------------ | ------------------------------------------------------------------ | ------------------------- |
| IMAP   | `imap.zoho.com`                | `imappro.zoho.com`                                                 | 993 TLS                   |
| SMTP   | `smtp.zoho.com`                | `smtppro.zoho.com`                                                 | 465 TLS oder 587 STARTTLS |

Verwenden Sie für beide Dienste Ihre vollständige Zoho-Adresse. Übernehmen Sie die [Servernamen für Ihr Konto](https://www.zoho.com/mail/help/imap-access.html), da sie je nach Region und Kontotyp abweichen können.

## Proton Mail Bridge {#proton-mail-bridge}

Voraussetzung ist ein [Proton-Mail-Tarif mit Bridge](https://proton.me/mail/bridge). Starten Sie Bridge und den MCP-Prozess in derselben Netzwerkumgebung: `127.0.0.1` auf dem Host und `127.0.0.1` im Container sind nicht dieselbe Adresse.

Installieren Sie Bridge, melden Sie sich an und öffnen Sie für die ausgewählte Adresse **Mailbox details**. Übernehmen Sie Bridge-Benutzernamen, Bridge-Passwort, Ports und TLS-Modus. Das Bridge-Passwort ist nicht Ihr Proton-Kontopasswort.

| Dienst | Üblicher Host | Standardport | Verschlüsselung und Anmeldename                    |
| ------ | ------------- | ------------ | -------------------------------------------------- |
| IMAP   | `127.0.0.1`   | 1143         | TLS oder STARTTLS laut Bridge; Bridge-Benutzername |
| SMTP   | `127.0.0.1`   | 1025         | TLS oder STARTTLS laut Bridge; Bridge-Benutzername |

Die Vorlage **Proton Bridge** schlägt die lokalen STARTTLS-Vorgaben vor. Überprüfen Sie sie anhand der tatsächlichen **Mailbox details**. Bridge verwendet ein [selbstsigniertes Zertifikat](https://proton.me/support/bridge-ssl-connection-issue). Wenn die Prüfung fehlschlägt, beachten Sie die [eng begrenzte Ausnahme für eine vertrauenswürdige lokale Bridge](/de/security/#tls-certificate-verification). Der [Bridge-Leitfaden](/de/providers/proton-mail-bridge/) erklärt die Zuordnung der Felder und die Prüfung beider Verbindungen.

## Outlook.com und Microsoft 365 {#outlook-microsoft-365}

Für IMAP verlangen Outlook.com, Hotmail, Live und Exchange Online OAuth2. Die passwortbasierte IMAP-Anmeldung von `mcp-email-server` kann diese Postfächer nicht direkt anbinden. Ein App-Passwort ersetzt OAuth2 nicht; auch das Aktivieren von SMTP AUTH stellt keinen passwortbasierten IMAP-Zugang her.

| Postfach                        | IMAP                            | SMTP                                 | Anmeldename                  |
| ------------------------------- | ------------------------------- | ------------------------------------ | ---------------------------- |
| Outlook.com, Hotmail, Live      | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | Vollständige Postfachadresse |
| Microsoft 365 / Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | Vollständige Postfachadresse |

Betreibt Ihre Organisation einen separaten IMAP-Dienst mit Passwortanmeldung, fragen Sie Ihre Administration nach dessen Einstellungen und verwenden Sie die [manuelle Einrichtung](/de/providers/#custom-imap-smtp). Testen Sie mit `account test … incoming` nur den von der Administration bereitgestellten, passwortfähigen Endpunkt. Siehe [Outlook.com-Einstellungen](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com) und [Authentifizierung in Exchange Online](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online).

## QQ Mail {#qq-mail}

Aktivieren Sie in QQ-Webmail unter **Settings → Accounts** den Zugriff für externe Clients über **POP3/IMAP/SMTP**. Schließen Sie die erforderliche Verifizierung ab und verwenden Sie den erzeugten Autorisierungscode (授权码) in den Passwortfeldern.

| Dienst | Host          | Port und Verschlüsselung | Anmeldename                  |
| ------ | ------------- | ------------------------ | ---------------------------- |
| IMAP   | `imap.qq.com` | 993 TLS                  | Vollständige QQ-Mail-Adresse |
| SMTP   | `smtp.qq.com` | 465 TLS                  | Vollständige QQ-Mail-Adresse |

Bei IMAP-Suchen auf `imap.qq.com` werden Nicht-ASCII-Zeichen automatisch als UTF-8 in Anführungszeichen übertragen. Weitere Hinweise zu Einrichtung und Suche finden Sie im [Leitfaden für QQ Mail und NetEase](/de/providers/qq-netease-mail/).

## NetEase 163, 126 und Yeah Mail {#netease}

Aktivieren Sie in den Webmail-Einstellungen unter **POP3/SMTP/IMAP** den IMAP- und SMTP-Zugriff. Erstellen Sie einen [Client-Autorisierungscode](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b) und verwenden Sie ihn für beide Dienste als Passwort. Für Enterprise-Mail gelten eigene Einstellungen.

| Domain     | IMAP (993 TLS)  | SMTP (465 TLS)  | Anmeldename                  |
| ---------- | --------------- | --------------- | ---------------------------- |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | Vollständige NetEase-Adresse |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | Vollständige NetEase-Adresse |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | Vollständige NetEase-Adresse |

Der Server sendet automatisch ein kompaktes IMAP-`ID`, wenn der Anbieter die Erweiterung meldet. Werden bekannte Nachrichten bei der Suche nach Betreff, Absender oder Empfänger nicht gefunden, prüfen Sie die [lokale Header-Suche](/de/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search) und deren Grenzen. Der Schalter dafür lautet `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`.

## Alibaba Mail (Aliyun) {#aliyun-mail}

Die Administration muss den Zugriff über externe Clients erlauben. Prüfen Sie die Sicherheits- und Client-Einstellungen im Webmail. Falls Ihre Organisation ein separates Client-Passwort verlangt, erstellen Sie es dort und verwenden Sie es anstelle des Webmail-Passworts. Wählen Sie für Ihre Firmenadresse die Vorlage **Alibaba Mail**.

| Dienst | Host für Festlandchina | Port und Verschlüsselung | Anmeldename                  |
| ------ | ---------------------- | ------------------------ | ---------------------------- |
| IMAP   | `imap.qiye.aliyun.com` | 993 TLS                  | Vollständige Postfachadresse |
| SMTP   | `smtp.qiye.aliyun.com` | 465 TLS                  | Vollständige Postfachadresse |

Für andere Hostingregionen gilt [Alibabas regionale Servertabelle](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information). Diese lokale Anbindung nutzt IMAP/SMTP; der [Cloud-MCP-Dienst von Alibaba Mail](https://help.aliyun.com/en/document_detail/2925708.html) autorisiert Agenten separat für die eigenen Postfachwerkzeuge von Alibaba.
**Suche in Kopfzeilen.** In [#355](https://github.com/Wh1isper/mcp-email-server/issues/355) antwortete `imap.qiye.aliyun.com` auf IMAP-`SEARCH` mit Kopfzeilenfiltern mit `BAD`. Für diesen Host und `imap.mxhichina.com`, [Alibabas dokumentierte frühere Adresse](https://help.aliyun.com/en/document_detail/36576.html), gilt bei Betreff-, Absender- und Empfängerfiltern standardmäßig `local`. Andere Hosts bleiben bei `server`. `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` oder das Legacy-Kontofeld `imap_search_mode` kann den Standard explizit mit `server` oder `local` überschreiben.

## Tencent Exmail {#tencent-exmail}

Die Administration muss IMAP/SMTP für externe Clients freigeben. Aktivieren Sie den Dienst in den Sende- und Empfangseinstellungen des Webmail-Postfachs. Bei aktiviertem sicheren Login erzeugen Sie in den Kontosicherheits- oder Verknüpfungseinstellungen ein Client-Passwort (客户端专用密码). Andernfalls gelten die von Ihrer Administration vorgegebenen Zugangsdaten.

| Dienst | Host                 | Port und Verschlüsselung | Anmeldename                        |
| ------ | -------------------- | ------------------------ | ---------------------------------- |
| IMAP   | `imap.exmail.qq.com` | 993 TLS                  | Vollständige Firmenpostfachadresse |
| SMTP   | `smtp.exmail.qq.com` | 465 TLS                  | Vollständige Firmenpostfachadresse |

Wählen Sie für Ihre Firmendomain **Tencent Exmail** und nicht die Vorlage für private **QQ Mail**-Konten. Weitere Angaben finden Sie in [Tencents Einstellungen für Firmenpostfächer](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25).

## Benutzerdefiniertes IMAP und SMTP {#custom-imap-smtp}

Wählen Sie **IMAP/SMTP (benutzerdefiniert)** für Dienste wie Namecheap Private Email (`mail.privateemail.com`), Purelymail, Migadu, Hostinger oder Titan Email oder für einen eigenen Server, etwa Stalwart oder Dovecot mit SMTP-Submission. Der IMAP-Dienst muss eine Passwortanmeldung zulassen und vom MCP-Prozess erreichbar sein. Für den Versand benötigen Sie zusätzlich einen erreichbaren SMTP-Submission-Endpunkt.

Fragen Sie Ihren Anbieter oder Ihre Administration nach den veröffentlichten Hostnamen, Ports, TLS-Modi und passenden Zugangsdaten. IMAP und SMTP können unterschiedliche Anmeldenamen und Passwörter oder App-Passwörter benötigen.

| Dienst | Host                                 | Übliche Kombinationen     | Anmeldename      |
| ------ | ------------------------------------ | ------------------------- | ---------------- |
| IMAP   | Vom Anbieter oder der Administration | 993 TLS oder 143 STARTTLS | IMAP-Anmeldename |
| SMTP   | Vom Anbieter oder der Administration | 465 TLS oder 587 STARTTLS | SMTP-Anmeldename |

Der Hostname muss zum Serverzertifikat passen. Prüfen Sie nach dem Einrichten `incoming` und gegebenenfalls `outgoing`. Bei Problemen mit Ordnern für Gesendetes oder Entwürfe prüfen Sie die vom Server gemeldeten Ordnernamen und Flags mit `list_mailboxes`. Siehe [eigenen Ordner für gesendete Nachrichten festlegen](/de/guides/#save-messages-to-a-custom-sent-folder).

Für [Free Custom Domain Email](https://freecustomdomain.email/#setup) wählen Sie
die benutzerdefinierte IMAP/SMTP-Einrichtung. Erstellen Sie in Freemail unter
**Mail apps** ein App-Passwort und übernehmen Sie den dort angezeigten Hostnamen.
Der Standard ist `mail.freecustomdomain.email`. Verwenden Sie die vollständige
E-Mail-Adresse und das App-Passwort für IMAP über Port 993 mit TLS. Für den
Versand gelten dieselben Zugangsdaten für SMTP über Port 465 mit TLS oder
Port 587 mit STARTTLS.
