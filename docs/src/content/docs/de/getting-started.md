---
title: "Erste Schritte mit dem lokalen E-Mail-MCP-Server"
description: "Richten Sie ein E-Mail-Konto per Weboberfläche oder CLI ein, verbinden Sie Ihren MCP-Client über stdio und prüfen Sie den Zugriff."
---

Richten Sie ein E-Mail-Konto ein und verbinden Sie es über stdio mit Ihrem MCP-Client. Die [Konfiguration](/de/configuration/) beschreibt zusätzliche Konten, den Betrieb ohne Browser und erweiterte Einstellungen.

## Voraussetzungen {#requirements}

Sie benötigen Python ab 3.11 (getestet mit 3.11 bis 3.15), einen MCP-fähigen Client und IMAP-Zugangsdaten von Ihrem [E-Mail-Anbieter](/de/providers/). Für den Versand benötigen Sie zusätzlich SMTP-Zugangsdaten. Mit [uv](https://docs.astral.sh/uv/) können Sie die aktuelle PyPI-Version über `uvx` ohne dauerhafte Installation ausführen.

## Konto in der Weboberfläche einrichten {#configure-an-account-with-the-ui}

Führen Sie den folgenden Befehl in Ihrem Terminal aus:

```bash
uvx mcp-email-server@latest ui
```

Lassen Sie das Terminal geöffnet. Der Server lauscht auf `127.0.0.1` und öffnet einen einmalig gültigen Link im Browser. Mit `--no-open` wird der Link in einem angeschlossenen Terminal ausgegeben; mit `--port PORT` wählen Sie den lokalen Port. Teilen Sie weder diesen Link noch Zugangsdaten im Chat. Geben Sie Zugangsdaten nur in der lokalen Weboberfläche oder selbst im Terminal ein, nie über MCP.

Die Sprachauswahl in der oberen Leiste verwirft keine ungespeicherten Änderungen. **Auto (Browser)** verwendet die erste unterstützte Browsersprache und fällt sonst auf Englisch zurück. Verfügbar sind Englisch, vereinfachtes und traditionelles Chinesisch, Japanisch, Koreanisch, Deutsch, Französisch, Spanisch und Portugiesisch (Brasilien). Damit eine manuelle Auswahl beim nächsten Start erhalten bleibt, verwenden Sie dasselbe Browserprofil und denselben Port (`--port PORT`). Ohne Portangabe wird bei jedem Start ein temporärer Port gewählt.

1. Wählen Sie **Konten → Konto hinzufügen**. Sie können den Anbieter auswählen oder eine E-Mail-Adresse eingeben, um ihn anhand einer bekannten Domain zu erkennen. Bei einer eigenen Firmendomain wählen Sie den Anbieter direkt, damit dessen Servervorgaben übernommen werden. Die **Einrichtungsanleitung** erklärt, ob Sie ein Passwort, ein App-Passwort oder einen Autorisierungscode benötigen. Beim ersten Start wird ein privater lokaler Speicher eingerichtet. Werden frühere Einstellungen gefunden, können Sie sie unter **Frühere Einstellungen importieren** prüfen und übernehmen.
2. Prüfen Sie die Angaben unter **Posteingangsserver**. Aktivieren Sie **Postausgang (SMTP)** nur für Konten, die senden sollen, und geben Sie die passenden Zugangsdaten ein. Tragen Sie unter **Einstellungen → Zugriff und Sicherheit** einen zulässigen Empfänger ein. Eine leere Empfängerliste sperrt den Versand.
3. Speichern Sie das Konto. Unter **Passwort** können Sie Zugangsdaten später ändern. Unter **Berechtigungen und Tags** legen Sie bei Bedarf Rechte, einen Entwurfsordner oder IMAP-Tags fest. **Einstellungen → Diagnose und Einrichtung** zeigt lokale Prüfungen zu Konten und Suche. Die Anmeldung beim Anbieter prüfen Sie mit dem unten beschriebenen CLI-Befehl.

Neue verwaltete Kataloge sperren lokale Dateianhänge. Öffnen Sie **Einstellungen → Zugriff und Sicherheit → Dateien dieses Servers anhängen** und wählen Sie **Nur erlaubte Verzeichnisse**, um einen dafür vorgesehenen Ordner freizugeben. [Dateien dieses Servers anhängen](/de/security/#local-attachment-sources)

### Aus einem ausgecheckten Repository starten {#version-availability}

Führen Sie `uv sync` und anschließend `uv run mcp-email-server ui` aus. Verwenden Sie im MCP-Client `uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio`. Weboberfläche und MCP-Prozess sollten dieselbe Version verwenden, insbesondere bei Änderungen am Datenbankschema.

## Konto mit der CLI im verwalteten Modus einrichten {#configure-an-account-with-the-managed-cli}

Installieren Sie den Befehl unter einem stabilen Pfad und richten Sie den SQLite-Katalog ein:

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

`account add` liest das Passwort aus Ihrer Terminaleingabe, nicht aus den Befehlsargumenten. `account test` liefert ein auch für Agenten lesbares Diagnoseergebnis und erteilt keine weiteren Verwaltungsrechte. Die Voraussetzungen für Eigentümer, Dateirechte, Sperren und lokale NTFS-Pfade stehen unter [Sicherheit](/de/security/#managed-credential-storage). Der verwaltete Modus weicht weder auf Klartext-TOML noch auf schwächere Dateisystemprüfungen aus. Bei einer Neuinstallation wird er sofort ausgewählt, sofern keine vorhandene V1-Konfiguration einen geprüften Import erfordert. Starten Sie den MCP-Client neu, wenn `config status` dies verlangt. Details zu SMTP, Standardeingabe, Diagnose und Moduswechsel finden Sie unter [Einrichtung per CLI](/de/configuration/#managed-cli-setup).

## MCP-Client konfigurieren {#configure-the-mcp-client}

Ergänzen Sie die Serverdefinition und starten Sie den Client neu:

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

Diese JSON-Konfiguration gilt für [Claude Desktop](/de/clients/claude-desktop/) und andere Clients, die `mcpServers` verwenden. Für [Claude Code](/de/clients/claude-code/) und [Codex](/de/clients/codex/) stehen ein Plugin und die direkte stdio-Anbindung zur Verfügung. Für [OpenClaw](/de/clients/openclaw/) gibt es eine eigene Anleitung. Konten und Zugangsdaten verwalten Sie weiterhin lokal.

### Cursor {#cursor}

Fügen Sie den JSON-Eintrag oben zu `~/.cursor/mcp.json` für alle Projekte oder zu `.cursor/mcp.json` im Stammverzeichnis des gewünschten Projekts hinzu. Ist die Datei bereits vorhanden, ergänzen Sie `mcpServers`, statt bestehende Einträge zu überschreiben. Laden Sie Cursor neu und prüfen Sie, ob `mcp-email-server` in der Liste der MCP-Server erscheint. Die [MCP-Anleitung von Cursor](https://cursor.com/guides/coding-agent-mcp) erläutert die Geltungsbereiche.

### Hermes Agent {#hermes-agent}

Die [Anleitung für Hermes Agent](/de/clients/hermes-agent/) zeigt die lokale YAML-Konfiguration, das Neuladen mit `/reload mcp` und den Umgang mit mehreren Konten bei kleinen Werkzeugantworten.

## Verbindung prüfen {#verify-the-connection}

1. Bitten Sie den neu gestarteten Client, die verfügbaren E-Mail-Konten aufzulisten (`list_available_accounts`). Wählen Sie für den Abruf ein Konto mit `can_receive=true`; für den Versand benötigen Sie `can_send=true`. Ist die Liste leer, richten Sie das Konto selbst lokal ein. Der Agent soll keine Zugangsdaten anfordern.
2. Lassen Sie die letzten Nachrichten des Kontos auflisten (`list_emails_metadata`). Der Client kann die Nachrichten sehen, die er abruft. Verbinden Sie deshalb nur einen MCP-Client, dem Sie Ihre E-Mails anvertrauen.
3. Prüfen Sie SMTP im verwalteten Modus vor dem ersten Versand mit `mcp-email-server account test ACCOUNT outgoing`. Der Befehl meldet sich an, übergibt die konfigurierte Kontoadresse mit `MAIL FROM` und setzt die Transaktion zurück, ohne `RCPT TO` oder `DATA` zu senden. Erfolg bestätigt daher keine Zustellung. Die Weboberfläche bietet keine entsprechende Testfunktion. Zum Versand benötigen Sie gültiges SMTP, die Berechtigung `send` und einen Eintrag für den Empfänger unter **Zulässige Empfänger**. Der Eintrag `send_email` im festen MCP-Werkzeugkatalog allein bedeutet nicht, dass der Versand erlaubt ist.

Wird das Konto gefunden, aber eine Mailoperation schlägt fehl, prüfen Sie Host, Port, TLS-Modus, Anmeldenamen und Passwort. Weitere Hinweise stehen unter [Fehlerbehebung](/de/troubleshooting/).

## Auf Local Email App V2 umsteigen {#upgrading-to-local-email-app-v2}

PyPI-Versionen bis einschließlich 0.16.0 boten `add_email_account` an, das Zugangsdaten entgegennahm und in die alte TOML-Konfiguration schrieb. V2 hat dieses MCP-Werkzeug ersatzlos entfernt. Entfernen Sie vor dem Upgrade Aufrufe und Freigaben dafür aus Prompts, Automatisierung und Client-Konfiguration. Starten Sie danach sämtliche MCP-Clients neu, damit sie `tools/list` erneut abrufen.

Vorhandene TOML-Konten bleiben im Modus `legacy` nutzbar. Für den Wechsel initialisieren Sie das Ziel, prüfen Sie die Vorschau von `config import-legacy`, bestätigen Sie den Import ausdrücklich und testen Sie die Konten. Die Vorbereitung belässt den bisherigen Modus; nur ein vollständiger erfolgreicher Import mit ausschließlich unterstützten Kontotypen aktiviert den verwalteten Modus automatisch. Bei Fehlern oder nicht unterstützten Anbietern bleibt `legacy` ausgewählt. Der Import verändert weder die ursprüngliche TOML-Datei noch die alten Schlüsselbundeinträge. Die Vorschau berücksichtigt vollständige Umgebungskonten und Richtlinien-Overrides gemäß der bestehenden Vorrangregeln; Zugangsdaten werden erst beim bestätigten Import gelesen. Folgen Sie den [Importschritten](/de/configuration/#import-stored-legacy-configuration) und starten Sie den MCP-Client neu, wenn die Anwendung dazu auffordert.

### Verwalteten Katalog aktualisieren {#upgrading-an-existing-managed-catalog}

Die Anwendung migriert Kataloge der Versionen 3 bis 10 beim ersten Zugriff auf Version 11. Vorhandene Einstellungen bleiben erhalten; die bisherige Einstellung für gesendete Kopien bleibt explizit gesetzt. Beenden Sie alte Prozesse, erstellen Sie eine konsistente private Sicherung und aktualisieren Sie Weboberfläche, CLI und MCP gemeinsam. Ältere Versionen können das neue Schema nicht lesen: Ein Paket-Downgrade allein macht die Migration nicht rückgängig. Beachten Sie die [Upgrade-Anleitung](/de/configuration/#upgrading-a-managed-catalog-to-v9). TOML- und Umgebungskonten werden nicht automatisch umgestellt.

Wenn Sie OpenPGP/MIME nutzen, lesen Sie den Abschnitt zur [lokalen PGP/MIME-Entschlüsselung](/de/configuration/#local-pgpmime-decryption). Sie steht nur über stdio zur Verfügung und ist standardmäßig aus.

## Paket dauerhaft installieren {#install-the-package-permanently}

Installieren Sie das Paket in einer verwalteten Python-Umgebung:

```bash
pip install mcp-email-server
mcp-email-server ui
```

Setzen Sie in der MCP-Konfiguration `"command": "mcp-email-server"` und `"args": ["stdio"]`. Liegt der Befehl nicht im `PATH` des Clients, ermitteln Sie den absoluten Pfad mit `which mcp-email-server`, unter Windows mit `where mcp-email-server`. Für den verwalteten Speicher gilt auch hier die [Windows-Dateisystemgrenze](/de/security/#windows-filesystem-boundary): lokales festes NTFS-Laufwerk, unterhalb eines geprüften Verzeichnisses, ohne UNC-Pfade, Netzlaufwerke, Gerätenamensräume oder alternative Datenströme.

## Offizielles Container-Image verwenden {#run-the-official-container-image}

Linux-Images für `amd64` und `arm64` stehen seit Version 1.6.2 unter `ghcr.io/wh1isper/mcp-email-server` bereit. Die alte Registry-Adresse `ghcr.io/ai-zerolab/mcp-email-server` wird nicht mehr aktualisiert. Legen Sie für reproduzierbare Bereitstellungen einen Versions-Tag fest:

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

Der Entrypoint ist `mcp-email-server`, der Standardbefehl `stdio`. Für den MCP-Client verwenden Sie `docker run --rm -i`, damit die Standardeingabe verbunden bleibt. Konfiguration per Umgebung geben Sie mit `--env-file /absolute/path/to/mcp-email-server.env` zur Laufzeit weiter. Halten Sie die Datei außerhalb des Quellbaums und beschränken Sie ihre Dateirechte. Übergeben Sie keine Zugangsdaten als Build-Argumente. Umgebungskonten benötigen keinen dauerhaften Containerspeicher.

Für einen verwalteten Katalog unter POSIX binden Sie ein privates Verzeichnis mit Modus `0700` ein, verwenden die numerische UID/GID des Host-Benutzers und setzen `MCP_EMAIL_SERVER_CONFIG_PATH` auf eine explizite Datei im eingebundenen Verzeichnis. Verwenden Sie dieselben Angaben für `config init`, `account` und den Start des Servers. Die Oberfläche lauscht auch im Container nur auf dessen Loopback-Adresse; Portfreigaben machen sie nicht zu einer Remote-Oberfläche. Verwenden Sie die Weboberfläche auf dem Host oder die CLI im Container.

Für Streamable HTTP müssen Sie den Startbefehl und die Bind-Adresse ausdrücklich ändern und die erlaubten Host- und Origin-Werte genau setzen. Prüfen Sie vor einer Freigabe die [Transport- und Reverse-Proxy-Grenzen](/de/transports/#reverse-proxies).

## Ohne Weboberfläche konfigurieren {#configure-without-the-ui}

Verwenden Sie die [verwaltete CLI](/de/configuration/#managed-cli-setup) oder für Container und CI die [Umgebungsvariablen](/de/configuration/#environment-variable-reference) des Kompatibilitätsmodus. Ein minimales Umgebungskonto benötigt `MCP_EMAIL_SERVER_ACCOUNT_NAME`, `MCP_EMAIL_SERVER_EMAIL_ADDRESS`, `MCP_EMAIL_SERVER_IMAP_HOST` und das über einen geschützten Kanal zugeführte `MCP_EMAIL_SERVER_PASSWORD`. Für SMTP konfigurieren Sie zusätzlich `MCP_EMAIL_SERVER_SMTP_HOST` und die zum Dienst passenden Einstellungen; die Versandberechtigungen und die Empfängerliste gelten weiterhin.

Ein direkt eingetragenes Passwort liegt in der Client-Konfiguration und der Prozessumgebung im Klartext vor; `credential_storage` schützt es dort nicht. Verwenden Sie vorzugsweise die Secret-Verwaltung des Clients, der CI oder der Containerplattform. Falls ein Klartextwert unvermeidlich ist, schützen Sie die Datei vor anderen Benutzern und halten Sie sie aus Versionsverwaltung und Diagnoseausgaben heraus. Migrieren Sie Umgebungskonten über den geprüften Import, nicht über Chat oder MCP.

## Nächste Schritte {#next-steps}

- [Weitere Konten und TLS konfigurieren](/de/configuration/)
- [MCP-Werkzeuge kennenlernen](/de/tools/)
- [Zulässige Absender und Empfänger festlegen](/de/security/)
- [HTTP-Transport einrichten](/de/transports/)

Für den Aliasversand ergänzen Sie die gewünschte Adresse unter **Kontodetails → Absenderadressen**. Beispiele für Muster und CLI-Befehle finden Sie unter [Absenderadressen](/de/configuration/#sender-addresses).
