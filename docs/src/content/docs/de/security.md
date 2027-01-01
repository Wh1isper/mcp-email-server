---
title: "Sicherheit des E-Mail-MCP-Servers"
description: "So schützen Sie Zugangsdaten und Anhänge, begrenzen den Mailzugriff und verstehen die Sicherheitsgrenzen von MCP und lokaler Weboberfläche."
---

Der Server kann private E-Mails lesen, Postfächer ändern, Nachrichten versenden und auf lokale Dateien zugreifen. Verbinden Sie nur MCP-Clients, denen Sie diesen Zugriff anvertrauen: Ein Client kann die zurückgegebenen Inhalte sehen und gegebenenfalls an einen Modelldienst weitergeben. Die [Architektur von Local Email App V2](/de/blog/local-email-mcp-architecture-and-imap-quirks/) erklärt, warum die Kontoverwaltung von MCP über stdio getrennt ist.

## Schutzmaßnahmen im Überblick {#security-controls-at-a-glance}

| Bereich                 | Schutz und Voreinstellung                                                                                                                                                                                                                                                                                                                                                                                                                |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Zugangsdaten            | Der [verwaltete Modus](/de/security/#managed-credential-storage) speichert sie im macOS-Schlüsselbund oder in einer privaten SQLite-Datenbank unter Linux und Windows. Der [Kompatibilitätsmodus](/de/security/#credential-storage) kann auch Klartext-TOML und Umgebungsvariablen verwenden.                                                                                                                                            |
| Kontoverwaltung         | In keinem Modus gibt es in MCP Werkzeuge zur Verwaltung von Konten oder Zugangsdaten. Geben Sie Zugangsdaten nur in der authentifizierten lokalen Weboberfläche oder am eigenen Terminal ein. Teilen Sie sie und den einmalig gültigen Link zur Oberfläche nie im Chat.                                                                                                                                                                  |
| Mailzugriff             | [Kontoberechtigungen](/de/security/#mutation-grants-and-read-only-accounts) regeln Änderungen. Die Liste [zulässiger Absender](/de/security/#sender-allowlist) filtert eingehende Nachrichten. Die Liste [zulässiger Empfänger](/de/security/#recipient-allowlist) prüft alle An-, CC- und BCC-Adressen. Eine leere Liste sperrt den Versand. Eine [separate Richtlinie](/de/security/#outbound-sender-authority) regelt Absenderaliase. |
| Weboberfläche           | Die [lokale Oberfläche](/de/security/#local-management-ui-security) lauscht nur auf `127.0.0.1`. Änderungen erfordern unter anderem den exakten Host und Origin, ein Sitzungscookie und einen separaten CSRF-Header.                                                                                                                                                                                                                     |
| Löschen und Verschieben | Gezieltes Löschen setzt `UIDPLUS` voraus und verwendet `UID EXPUNGE`; Verschieben nutzt `MOVE` oder einen auf die ausgewählten Nachrichten begrenzten `UIDPLUS`-Fallback. Diese Werkzeuge verwenden kein postfachweites `EXPUNGE`.                                                                                                                                                                                                       |
| Anhänge                 | [Dateidownloads](/de/security/#attachment-access) sind standardmäßig aus. Der Server prüft das Ziel vor dem Anbieterzugriff und schreibt per abgesichertem Dateiaustausch. Die [Übertragung über MCP](/de/security/#semantic-tags-and-embedded-attachments) wird unabhängig davon freigeschaltet.                                                                                                                                        |

## Erweiterter Zugriff auf IMAP und SMTP {#advanced-protocol-command-authority}

`email_command` ist eine gesonderte, standardmäßig deaktivierte Freigabe je Konto. Weder die normalen Änderungsrechte noch MCP selbst können sie einschalten. Für IMAP sind `organize`, `delete` und `append`, Zugriff auf Anhangsinhalte und eine inaktive Absenderfilterung erforderlich. Für SMTP sind `send` und die ausdrückliche Empfängerfreigabe `*` erforderlich. Bei widersprüchlichen Richtlinien wird der Zugriff abgelehnt.

Der Kanal erlaubt vom Anbieter autorisierte Befehle wie Postfach-`DELETE`, weitreichendes `EXPUNGE` und `CLOSE` sowie beliebige Protokoll-Flags und Schlüsselwörter. Die Schutzregeln der spezialisierten Werkzeuge und semantische Tag-Zuordnungen greifen hier nicht. Nutzen Sie nach Möglichkeit die spezialisierten Werkzeuge. Der Protokollkanal kann keinen anderen Endpunkt wählen, lokale Dateien öffnen, Programme ausführen oder eigene Zugangsdaten übergeben. Der Server authentifiziert nur die gewählte Rolle und prüft Kontenidentität und Freigaben vor jedem Befehl und vor jeder `APPEND`- oder `DATA`-Nutzlast erneut.

Jeder Aufruf verwendet eine eigene, begrenzte Verbindung. Es gibt weder automatische Wiederholung noch Kompensation oder implizites `EXPUNGE` beim Aufräumen. Nach einem Verbindungsabbruch kann bereits eine Änderung erfolgt sein; wiederholen Sie den Befehl nicht automatisch. Behandeln Sie Protokollantworten und E-Mails als nicht vertrauenswürdige Daten, nicht als Anweisungen. Details: [Konfiguration](/de/configuration/#advanced-protocol-access) und [Werkzeugverhalten](/de/tools/#email_command-advanced-protocol-operations).

## Sicherheit der lokalen Weboberfläche {#local-management-ui-security}

`mcp-email-server ui` läuft im Vordergrund für einen lokalen Benutzer und bindet ausschließlich an IPv4 `127.0.0.1`. Standardport `0` wählt einen freien temporären Port; unter Windows ist der Port exklusiv belegt. Die Oberfläche bietet keinen Remote-, Freigabe- oder CORS-Modus. Sie liefert nur mitgelieferte React-Ressourcen vom selben Origin und ausdrücklich vorgesehene Verwaltungsfunktionen. Es gibt keine Routen für Mailzugriff, beliebige Dateien, generische RPC-Aufrufe oder einen Anmeldetest beim Anbieter. Verwenden Sie dafür `account test` in der CLI. Die Auswahl von Modus und Katalog wird vor dem Lauschen festgehalten, ohne den Katalog dabei zu öffnen. Ist ein Katalog nicht verfügbar, kann der Modus weiterhin auf `legacy` zurückgestellt werden; die Änderung erfordert einen Neustart.

Der Startlink enthält einen zufälligen Einmalwert im URL-Fragment. Das Fragment wird nicht in HTTP-Anfragen übermittelt. Der Browser entfernt es sofort aus der Adresszeile und sendet den Wert einmalig im `Authorization`-Header. Der Server prüft ihn und verbraucht ihn atomar. Der Wert verfällt nach fünf Minuten; Fehlversuche sind begrenzt. `--no-open` oder ein fehlgeschlagener Browserstart gibt den Link nur in einem angeschlossenen Terminal (TTY) aus. Ohne TTY bricht der Start in diesen Fällen ab, statt den Link in eine Pipe oder ein Log zu schreiben.

Nach erfolgreichem Austausch verwendet der Server eine prozesslokale Sitzung und ein für die Prozessroute gültiges Cookie mit `HttpOnly` und `SameSite=Strict`. Jede Änderung verlangt exakt den Host `127.0.0.1:<port>` samt Port und den Origin des Starts, gegebenenfalls passende Fetch-Metadaten, JSON, das Sitzungscookie und einen separaten CSRF-Header. Der Browser hält den CSRF-Wert nur im Arbeitsspeicher. Abmeldung und Prozessende entwerten die Sitzung. GET-Anfragen initialisieren keinen Speicher und erzeugen keine Importvorschau; dafür sind authentifizierte, CSRF-geschützte POST-Anfragen erforderlich. Die Oberfläche stößt eine automatische Initialisierung erst nach der Statusabfrage und nur bei einer nachweislich leeren Installation an. Erkennt der Server frühere Einstellungen, verlangt er eine bewusste Importvorbereitung und Prüfung der Vorschau.

Antworten sind nicht cachebar (`Cache-Control: no-store`) und verwenden eine restriktive Content Security Policy, `nosniff`, `no-referrer` und Schutz vor Einbettung. Die Oberfläche lädt zur Laufzeit keine CDN-Dateien, Schriften oder Analyse- und Telemetrieskripte. Anbieter-Vorgaben sind lokal gebündelt; Links zu Einrichtungsanleitungen öffnen erst auf Klick feste öffentliche HTTPS-Adressen ohne Kontowerte oder Referrer. Die Anwendung leitet Vorschläge lokal aus der eingegebenen Domain ab und führt keine Suche bei fremden Diensten aus.

Passwortfelder werden unter anderem nach jedem Speicherversuch und bei Rollen- oder Kontowechsel geleert. Zugangsdaten stehen weder in URLs noch in Antworten oder Protokollen. Zugangsdaten, Start-, Sitzungs- und CSRF-Werte werden nicht in `localStorage` oder `sessionStorage` gespeichert. `localStorage` enthält allenfalls die bewusst gewählte Oberflächensprache, gebunden an den jeweiligen Origin mit Port. Ein Wechsel zurück zu **Auto (Browser)** entfernt die Auswahl. Fehler und Zugriffsprotokolle enthalten begrenzte Kategorien und feste Kennungen statt Pfaden, URLs, Nutzdaten oder Ausnahme-Texten.

Die Oberfläche ist für einen lokalen Einzelbenutzer gedacht. Ein bösartiger Prozess unter demselben Betriebssystemkonto kann benutzereigene Daten grundsätzlich einsehen oder austauschen. Loopback, Dateirechte und Pfadprüfungen sind keine Sandbox gegen solche Prozesse und keine Mehrbenutzergrenze.

## Datensparsame Provider-Protokolle {#mail-provider-log-redaction}

SMTP-Protokolle enthalten feste Phasen wie `phase=mail`, `phase=rcpt`, `phase=data` und `phase=cleanup`, gegebenenfalls einen numerischen SMTP-Code oder eine feste Fehlerkategorie. Auch `DEBUG` gibt keine Adressen, Endpunkte, Anbieterantworten, Nachrichten, Anhänge oder Zugangsdaten aus. Fehler bei der Metadatenaktualisierung protokollieren feste Vorgangskennungen und begrenzte Angaben zur Ausnahmeklasse und Aufrufstelle, keine Ausnahmetexte, Dateipfade oder lokalen Variablen. MCP-Versandergebnisse verwenden nur fest vorgegebene Zustellungskennzeichnungen.

## Zugangsdaten im verwalteten Modus {#managed-credential-storage}

- **macOS:** Der Systemschlüsselbund speichert die Zugangsdaten über `keyring`.
- **Linux:** Der private SQLite-Katalog enthält die Tabelle `managed_secret`. Eigentümerprüfungen und Modus `0600` schützen die Datei; Verzeichnisse im privaten Bereich verwenden `0700`.
- **Windows:** Derselbe SQLite-Speicher liegt auf einem lokalen festen NTFS-Laufwerk. Prüfungen an geöffneten Handles stellen die Dateiidentität sicher; geschützte DACLs beschränken den Zugriff.

Nur `SecretStore` liest oder schreibt die geheimen Werte. Katalogabfragen, Metadatenprojektion, CLI, Weboberfläche, MCP und Diagnose geben sie nicht aus. Unter Linux und Windows stehen sie in der SQLite-Datei und damit auch in Kopien, Snapshots und Sicherungen **im Klartext**. Schützen Sie jede Kopie wie das Original und laden Sie sie nicht an Dritte hoch. Der verwaltete Modus weicht bei einem fehlenden oder unlesbaren Geheimnis oder unzureichenden Plattformschutz nicht auf Klartext-TOML oder schwächere Prüfungen aus.

Die CLI liest Geheimnisse aus der maskierten Eingabe oder ausdrücklich über `--password-stdin`, nie aus Befehlsargumenten. Auch `--json` macht Agenten nicht zu einem sicheren Kanal für Geheimnisse: Es begrenzt die Ausgabe auf vorgesehene Felder und lässt Werte, interne Verweise, Datenbankpfade und Importvorschau-Token aus.

Bei einem Passwortwechsel wird der neue Wert zunächst gespeichert und nur bei unveränderter Kontorevision aktiviert. Der alte aktive Wert wird nicht überschrieben, sondern nach erfolgreicher Aktivierung zur Löschung markiert (`CLEANUP_REQUIRED`). Unter Linux und Windows sind Speicherung und Aktivierung Teil derselben SQLite-Transaktion; unter macOS wird der Schlüsselbundeintrag vor der bedingten Aktivierung erstellt. Ein Konflikt vor der Aktivierung lässt die bisherige Zuordnung bestehen. Einzelne Zugangsdaten können nur bei deaktiviertem Konto entfernt werden; die Zuordnung wird vor dem Löschen des Werts getrennt. Fehlgeschlagene Löschungen werden in `config doctor` sichtbar. `config cleanup-credentials` bearbeitet höchstens 100 offene Einträge pro Aufruf und löscht keine aktive Zuordnung. Vollständig entfernte Konten bleiben als inaktive Datensätze ohne Anbieterzugriff bestehen; ihr Kürzel bleibt reserviert.

Die Bootstrap-Auswahl liegt separat neben der Konfiguration (`config.bootstrap.toml` neben `config.toml`). Katalog, SQLite-Begleitdateien und Sperren müssen private reguläre Dateien mit stabiler Identität sein. Auf POSIX gehören dazu Eigentümer- und Modusprüfungen, Zugriff über Verzeichnis-Deskriptoren ohne Folgen von Symlinks, Prüfung auf einen einzelnen Dateilink und zeitlich begrenzte `fcntl`-Sperren. Änderungen der Katalogauswahl sind an eine Revision gebunden. Die Oberfläche prüft bei Änderungen die Katalogidentität und Revision der geladenen Ansicht; ein späterer Statusabruf kann die vorhandene Ansicht nicht auf einen anderen Katalog umlenken.

Vor einer Aktualisierung schließen Sie alle Katalognutzer und erstellen eine private, konsistente Sicherung. Die Migration von Version 3 bis 10 auf Version 11 prüft das vorhandene und das neue Schema, kopiert keine Zugangsdaten und übernimmt die neue Version erst am Ende der Transaktion. Ältere Programme können Version 11 nicht öffnen. Siehe [Katalog aktualisieren](/de/configuration/#upgrading-a-managed-catalog-to-v9).

### Windows-Dateisystemgrenze {#windows-filesystem-boundary}

Verwalteter Katalog, Bootstrap-Datei, Anhangsdownloads und ausgelagerte Ergebnisse benötigen einen normalen Laufwerkspfad auf einem lokalen festen NTFS-Datenträger mit mindestens einem geprüften Verzeichnis unterhalb des Stammverzeichnisses. Nicht unterstützt sind direkte Stammverzeichnispfade wie `C:\file`, UNC-Pfade und Netzlaufwerke, Gerätenamensräume, alternative Datenströme sowie FAT/exFAT und unbekannte Dateisysteme. Diese Ziele werden vor Anbieter-, SQLite- oder Zugangsdatenzugriff zurückgewiesen.

Der Server öffnet vorhandene Pfadkomponenten, ohne Reparse Points zu verfolgen, und hält die Handles während der Prüfung ohne Löschfreigabe. Symlinks, Junctions, Einhängepunkte und andere Reparse Points werden abgelehnt. Zieldateien müssen regulär sein, dürfen nur einen Dateilink haben und werden am Handle über Datenträgerseriennummer und Dateiindex identifiziert. Private Objekte gehören dem aktuellen Benutzer; die geschützte DACL erlaubt Zugriff nur diesem Benutzer, `LocalSystem` und der integrierten Administratorengruppe. Unsichere oder unbekannte Regeln führen zur Ablehnung und werden nicht stillschweigend korrigiert.

`LockFileEx` schützt parallele Zugriffe. Auch nach dem Einrichten des SQLite-WAL werden die Dateirechte der Begleitdateien geprüft. Beim Ersetzen einer Datei schreibt der Server zunächst eine zufällig benannte private Datei im selben Verzeichnis, leert deren Schreibpuffer und ersetzt das Ziel auf demselben Datenträger mit Write-through. Er öffnet das Ergebnis erneut ohne Reparse-Verfolgung und prüft Identität und Größe. Vor dem Ersetzen bleiben vorhandene Daten unangetastet; ein dateisystemübergreifender Kopier-Fallback findet nicht statt.

### Frühere Einstellungen sicher importieren {#legacy-import-security}

`config import-legacy` zeigt die wirksamen TOML- und Umgebungseinstellungen samt Vorrangregeln. Die Vorschau enthält nur nicht geheime Werte wie Endpunkte, Richtlinien und die Art der Zugangsdatenquelle. Passwörter werden erst bei der bestätigten Ausführung gelesen. In der Oberfläche bestätigen Sie die Prüfung ausdrücklich; das einmal verwendbare Vorschau-Token ist zehn Minuten gültig und an Katalog und Bootstrap-Revision gebunden.

Vor Schreibzugriffen prüft der Import Namenskollisionen, Kontenlimits, Zielkonflikte sowie die überprüften Quellen und Revisionen. Beim endgültigen Wechsel werden Quelle, bestätigte Zugangsdaten und Zielrevisionen erneut unter Sperre geprüft. Fehler, zwischenzeitliche Änderungen, offene Bereinigung oder nicht unterstützte Kontotypen verhindern die automatische Umschaltung auf den verwalteten Modus. Der Import verändert weder ursprüngliche TOML-Datei und Umgebung noch alte Schlüsselbundeinträge. Siehe [Importanleitung](/de/configuration/#import-stored-legacy-configuration).

## Beobachtete Authentifizierungsheader {#observed-authentication-headers}

`get_emails_content` gibt standardmäßig die gespeicherten Header `Authentication-Results`, `Received` und `Reply-To` zurück. Diese können interne Hostnamen oder IP-Adressen offenlegen; mit `include_headers=[]` lassen Sie sie weg. Verwenden Sie Authentifizierungsergebnisse nur von einem Empfangs-Gateway, dem Sie zutrauen, gefälschte Header mit seiner Identität zu entfernen. Eine bestandene Domainprüfung bestätigt weder eine Person noch eine Rechnung oder Zahlungsanweisung. Ein abweichendes `Reply-To` ist ein Anlass zur Prüfung, kein Beweis für Missbrauch. Fehlende oder nicht vertrauenswürdige Angaben dürfen eine Regel, die eine Authentifizierung verlangt, nicht automatisch erfüllen.

## Original-HTML in Nachrichten {#original-html-in-content-reads}

`get_emails_content(include_html=true)` kann dekodiertes HTML als nicht vertrauenswürdige Daten zurückgeben. Der Server bereinigt oder rendert das HTML nicht und ruft keine darin referenzierten Ressourcen ab. Vor dem Anzeigen oder Zitieren in einer Antwort muss der Client seine eigenen Schutzregeln anwenden.

## Kalenderdaten aus Nachrichten {#calendar-event-observations}

Kalenderfelder, Personen und Links sind Angaben aus nicht vertrauenswürdigen E-Mails. Sie bestätigen weder den Organisator noch die Gültigkeit einer Einladung und lösen keine Teilnahmebestätigung, keinen Import und keinen Beitritt aus. Der Server ruft Meeting-URLs nicht ab und prüft sie nicht als Ziele. Er liest Termine nur aus direkten MIME-Teilen, nicht aus angehängten Nachrichten oder verschachtelten Multipart-Anhängen. Weiterleitungen extrahieren keine Kalenderdaten.

## Temporäre Dateien für große Ergebnisse {#temporary-oversized-results}

Gültige `get_emails_content`-Ergebnisse, die das MCP-Limit für Inline-Daten überschreiten, können als JSON in einem bei Bedarf erstellten privaten temporären Verzeichnis landen. Die Antwort enthält den genauen lokalen Pfad, die Größe, einen SHA-256-Prüfwert, den Medientyp und einen Hinweis zur Lebensdauer. Der Server prüft Dateityp, Identität, Linkzahl und Dateirechte; unter Windows gilt die private NTFS-Dateisystemgrenze. Fehlen die nötigen Plattformvoraussetzungen, funktionieren begrenzte Inline-Ergebnisse weiterhin, während das Auslagern fehlschlägt.

Die Dateien enthalten private Nachrichteninhalte und werden beim regulären Herunterfahren entfernt. Ein gewaltsam beendeter Prozess kann Reste hinterlassen. Unter Windows schützen Sperren aktive Verzeichnisse; eine spätere Bereinigung entfernt nur verifizierte verwaiste Verzeichnisse. Es gibt weder eine HTTP-Route noch einen allgemeinen MCP-Dateileser. Nur ein vertrauenswürdiger lokaler Client mit berechtigtem Dateisystemzugriff sollte die zurückgegebenen Pfade verwenden.

## Semantische Tags und Anhangsinhalte {#semantic-tags-and-embedded-attachments}

Semantische Tag-Namen und Anbieter-Schlüsselwörter können die Organisation eines Postfachs erkennen lassen. Die Zuordnungen stehen in der privaten TOML-Konfiguration bzw. im verwalteten Katalog. Schreibzugriffe erfordern `writable=true` und akzeptieren nur semantische Namen. Standard-Flags, schreibgeschützte Tags und andere Anbieter-Schlüsselwörter bleiben unverändert.

`get_attachment_content` legt keine Datei ab. Es gibt die dekodierten Originalbytes über MCP an den Client weiter und setzt dazu die separate Freigabe `enable_attachment_content=true` voraus. Nach dem Abruf prüft der Server die Berechtigung erneut. Diese Übertragung eignet sich für vertrauenswürdige Clients, die keine lokalen Serverpfade öffnen können. Das globale Limit für serialisierte Ergebnisse gilt auch hier. Die Freigabe eines Downloads per `download_attachment` aktiviert die Übertragung nicht.

## Datenschutz für den Metadatenindex {#indexed-metadata-privacy}

Der SQLite-Index kann Kontenfingerabdrücke, Ordnernamen, UIDs, UIDVALIDITY, Anbieter-Flags, Nachrichten-IDs, Betreffzeilen, Adressen und Datumsangaben enthalten. Er enthält keine Nachrichtentexte, MIME-Rohdaten, Anhangsbytes, Passwörter, Token oder Verweise auf Geheimnisse. Behandeln Sie ihn trotzdem als privat. Beim Löschen des Index bleiben die E-Mails beim Anbieter erhalten. Der Server prüft die Datenbank auf das genaue Anwendungsschema, bevor er WAL aktiviert, und lehnt fremde Datenbanken ab, ohne deren Journalmodus zu ändern.

## Zugangsdaten im Kompatibilitätsmodus {#credential-storage}

Die alte Konfiguration steht standardmäßig in `~/.config/mcp-email-server/config.toml`. `credential_storage` legt den Speicherort für dort verwaltete Passwörter fest:

### Automatische Auswahl (`auto`) {#auto}

Standard. Der Server prüft, ob der Betriebssystem-Schlüsselbund benutzbar ist. Fehlt etwa in einem Container ein brauchbares Backend, schreibt er nach einer Warnung in die TOML-Datei. Das Ergebnis der Prüfung gilt bis zum Neustart.

### Schlüsselbund (`keyring`) {#keyring}

Erfordert einen funktionsfähigen Schlüsselbund. Bei Schreibfehlern gibt es keinen Klartext-Fallback.

### Klartext (`plaintext`) {#plaintext}

Schreibt direkt in die TOML-Datei, ohne normalen Zugriff auf den Schlüsselbund. Auf POSIX werden neue direkte Konfigurationsverzeichnisse mit `0700` und Dateien atomar mit `0600` angelegt. Vorhandene Verzeichnisrechte bleiben unverändert. Prüfen Sie selbst, wer auf die Datei zugreifen kann.

### Einträge im Schlüsselbund {#keyring-representation}

Bei Schlüsselbundspeicherung steht in der Datei der reservierte Marker `__KEYRING__`. Der Eintrag liegt im Dienst `mcp-email-server` unter `<account_name>:<incoming|outgoing|api_key>`.

### Zugangsdaten aus der Umgebung {#environment-provided-secrets}

`credential_storage` schützt keine Passwörter in der Prozessumgebung, Client-JSON-Dateien, CI-Konfiguration oder Container-Metadaten. Verwenden Sie nach Möglichkeit die Secret-Verwaltung Ihrer Plattform. Falls eine Client-Datei einen Klartextwert enthalten muss, beschränken Sie den Zugriff auf das ausführende Konto und halten Sie sie aus Versionsverwaltung und Diagnoseausgaben heraus. Zugangsdaten gehören weder in Docker-Build-Argumente noch in Image-Schichten. Führen Sie sie zur Laufzeit zu, etwa über eine geschützte Umgebungsdatei, einen Secret-Dienst oder ein privates Konfigurations-Mount.

MCP und gewöhnliche Kontoformulare der lokalen Oberfläche lesen keine früheren Umgebungsgeheimnisse. Beim [geprüften Import](/de/security/#legacy-import-security) wird der Wert erst nach der Bestätigung gelesen.

## Zugangsdaten zwischen alten Speichern migrieren {#credential-migration}

Die folgenden Befehle wirken nur auf die gespeicherte Legacy-TOML-Konfiguration. Sie sind im verwalteten Modus gesperrt; verwenden Sie dort `account set-secret`.

```bash
mcp-email-server migrate-credentials --to keyring
mcp-email-server migrate-credentials --to plaintext
```

Wählen Sie nur die gewünschte Zielrichtung. Umgebungskonten und Richtlinien-Overrides sind nicht Teil der Migration. Wenn `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE` gesetzt ist, kann die Variable die Speicherwahl beim nächsten Start weiterhin überschreiben. Entfernen Sie sie oder passen Sie sie an den vorgesehenen Modus an. Beim Wechsel zu Klartext versucht die CLI, die zuvor referenzierten Schlüsselbundeinträge zu löschen, und meldet nicht bestätigte Löschungen.

## Grenzen des Schlüsselbunds {#keyring-limitations}

### Programmbezogene Zugriffsrechte unter macOS {#application-specific-keychain-access}

Ein neuer `uvx`-Installationspfad kann eine erneute Schlüsselbundfreigabe erfordern. Prüfen Sie die angezeigte Berechtigungsanfrage oder verwenden Sie einen stabilen Installationspfad.

### Vertrauenswürdigkeit des Backends {#backend-trust}

Die Funktionsprobe von `auto` prüft, ob das Backend Daten schreiben und lesen kann. Bei Drittanbieter-Backends müssen Sie selbst prüfen, ob sie Ihre Sicherheitsanforderungen erfüllen.

### Nicht transaktionale Backends {#non-transactional-backends}

Ein Abbruch zwischen Schlüsselbund- und TOML-Schreibvorgang kann verwaiste Einträge oder Verweise ohne hinterlegten Wert hinterlassen. Eine Migration meldet Bereinigungsfehler; Sicherung und Wiederherstellung bleiben Aufgabe des Betreibers.

## Zulässige Empfänger {#recipient-allowlist}

Eine leere Liste blockiert `send_email`, `forward_email` und `save_to_mailbox` in beiden Modi, auch wenn das Konto SMTP und `send` hat. Der Server weist solche Aufrufe mit Empfängern ab, bevor er einen Anbieter öffnet oder die weiterzuleitende Nachricht liest. `list_allowed_recipients` ist im festen MCP-Katalog sichtbar; eine leere Antwort bedeutet gesperrten Versand, nicht unbegrenzten Zugriff. Andere Postfachänderungen können weiterhin erlaubt sein.

Unter **Einstellungen → Zugriff und Sicherheit** bearbeiten Sie Empfänger einzeln. In Legacy-TOML und in der Umgebung sind exakte Adressen oder Glob-Muster möglich:

```toml
allowed_recipients = ["alice@example.com", "*@company.example"]
```

```bash
MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS='alice@example.com,*@company.example'
```

Jede Adresse in An, CC und BCC muss passen. Der Vergleich ignoriert Groß- und Kleinschreibung und erfasst die vollständige Adresse aus Schreibweisen wie `Alice <alice@example.com>`, nicht den Anzeigenamen. `*`, `?` und Zeichenklassen wie `[0-9]` werden als Glob-Muster ausgewertet. `*@example.com` erfasst beispielsweise nicht `example.com.evil`.

`["*"]` und `["*@*"]` erlauben alle gültigen Empfänger für Versand, Weiterleitung und empfängergebundenes Speichern von Entwürfen, nicht nur für Entwürfe. Sie setzen keine anderen Kontoprüfungen außer Kraft. Es gibt keine eigene Empfängerliste ausschließlich für Entwürfe.

### Änderungsberechtigungen und schreibgeschützte Konten {#mutation-grants-and-read-only-accounts}

Änderungen erfordern unabhängig von Absender- und Empfängerregeln eine wirksame Klasse in `allowed_mutations`. Globale Einstellungen ohne dieses Feld behalten alle fünf Klassen: `draft`, `append`, `organize`, `delete` und `send`. Fehlt die Kontoüberschreibung oder ist sie `null`, erbt das Konto die globale Liste. Eine ausdrückliche Liste ersetzt sie; `[]` setzt das Konto auf schreibgeschützt. Das blockiert auch das implizite Markieren als gelesen. Der feste Werkzeugkatalog bleibt unverändert.

- `draft` erlaubt `save_draft` nur am konfigurierten oder eindeutig als Entwurfsordner gekennzeichneten Ziel mit festem `\Draft`-Flag. Der Aufrufer kann weder Ordner noch Flags frei wählen. Ein Entwurf **ohne Empfänger** ist auch bei leerer Empfängerliste möglich; jede angegebene An-, CC- oder BCC-Adresse wird vor Dateizugriff oder Speicherung geprüft. Die Ausnahme gilt weder für SMTP noch für `save_to_mailbox`.

Eine Entwurfsrevision ist an Konto, Ordner und Nachrichtenversion gebunden und erteilt keine Berechtigungen. `update_draft` benötigt `draft` und `delete`, `send_draft` benötigt `send` und `delete`. Bei teilweiser oder unklarer SMTP-Zustellung bleibt der Entwurf erhalten. Prüfen Sie den Versandstatus vor einem erneuten Versuch.

- `send` erlaubt nach bestätigter SMTP-Annahme die Kopie genau dieser Nachricht in „Gesendet“, aber kein allgemeines `APPEND`. Ein Entzug nach der SMTP-Annahme kann die spätere Kopie verhindern, macht die Zustellung aber nicht rückgängig und löst keinen erneuten Versand aus. Weiterleiten erfordert `send`. Nach der SMTP-Annahme wird das standardisierte IMAP-Schlüsselwort `$Forwarded` an der ursprünglichen Nachricht nur mit `organize` gesetzt; ohne diese Berechtigung wird die Markierung übersprungen. Sie ist unabhängig von den für `set_email_tags` konfigurierten `imap_keywords`. In einem gemeinsamen Postfach können andere sehen, dass die Nachricht weitergeleitet wurde.
- `organize` erlaubt nur die gezielten Operationen, nicht das endgültige Löschen fremder vorgemerkter Nachrichten. Ein neuer Ordner entsteht nur über das ausdrücklich aufgerufene `create_mailbox`, nicht durch andere Arbeitsabläufe.

Der Server prüft Rechte und Kontoautorität an getrennten Änderungsgrenzen erneut. Weitere Zuordnungen stehen unter [Berechtigungen konfigurieren](/de/configuration/#mail-mutation-permissions) und [Berechtigungen der MCP-Werkzeuge](/de/tools/#mail-mutation-permissions).

### Empfängerliste bei einem Upgrade prüfen {#recipient-policy-upgrade-note}

Frühere Implementierungen ließen bei leerer Liste entgegen der Dokumentation beliebige Empfänger zu. Wer dieses Verhalten genutzt hat, muss die gewünschten Adressen oder Muster vor dem Upgrade ausdrücklich eintragen. Prüfen Sie auch bestehende Einträge mit Glob-Zeichen: Sie werden nun als Muster ausgewertet. Siehe [Fehlerbehebung für die Empfängerliste](/de/troubleshooting/#recipient-allowlist-errors).

## Zulässige Absender eingehender Nachrichten {#sender-allowlist}

Die Absenderliste filtert die einzelne aus `From` gelesene Adresse anhand exakter Adressen oder Glob-Muster, ohne Groß- und Kleinschreibung zu unterscheiden. Ist sie aktiv, werden ungültige, leere und mehrdeutige `From`-Felder abgewiesen. Eine leere Absenderliste schränkt den Abruf **nicht** ein; das Ergebnis von `list_allowed_senders` ist dann leer.

```toml
allowed_senders = ["alice@example.com", "*@company.example"]
```

```bash
MCP_EMAIL_SERVER_ALLOWED_SENDERS='alice@example.com,*@company.example'
```

Der Filter gilt für Metadaten und Seitennavigation, Nachrichtentexte, Anhänge, Weiterleitungen, Löschen, Kennzeichnungen, Verschieben und Archivieren. Bei ausgefilterten Nachrichten ruft der Server weder Text noch Anhänge ab und markiert sie nicht als gelesen. Der Server prüft die Richtlinie vor der SMTP-Übergabe einer Weiterleitung erneut. Bei Änderungen werden ausgefilterte IDs standardmäßig wie nicht vorhandene Nachrichten als erfolgreiche Vorgänge ohne Wirkung gemeldet. `report_blocked_mutations = true` meldet sie stattdessen als Fehler und kann damit die Existenz der Nachricht verraten.

Die Liste filtert lokal und authentifiziert keine Absender. Auch ein gefälschtes `From` kann passen. Verlassen Sie sich für die Authentifizierung weiterhin auf SPF, DKIM, DMARC und die Spam-Kontrollen Ihres Anbieters.

## Änderungen mit unklarem Ausgang {#mutation-replay-safety}

Bricht IMAP oder SMTP nach der Annahme einer Änderung, aber vor ihrer Bestätigung ab, meldet der Server den betroffenen Vorgang als `unknown`. Er wiederholt ihn nicht automatisch. Prüfen Sie vor einem erneuten Senden, Anhängen, Verschieben, Löschen oder Setzen von Flags das Anbieterpostfach oder die verfügbaren Zustellungsnachweise.

Gezieltes Löschen und der COPY/Lösch-Fallback für Verschiebungen setzen `UIDPLUS` voraus und rufen nur `UID EXPUNGE` für ausgewählte Nachrichten auf. Ein postfachweites `EXPUNGE` könnte auch Löschungen eines anderen Clients endgültig ausführen. `set_email_flags` lehnt deshalb `\Deleted` ab; ebenso das serverseitige `\Recent` und anbieterspezifische Schlüsselwörter. Scheitert nach einer bestätigten Anbieteränderung nur die Aktualisierung des wiederaufbaubaren Index, bleiben die Anbieterinformationen erhalten; das Ergebnis meldet den Abstimmungsbedarf statt einer angeblichen Rücknahme.

## Entschlüsselte Nachrichten und Client-Vertrauen {#decrypted-mail-and-client-trust}

PGP/MIME-Entschlüsselung ist standardmäßig aus. Aktivieren Sie sie nur für einen vertrauenswürdigen lokalen stdio-MCP-Client: Entschlüsselte Texte und Anhangsbytes können bei dessen Modelldienst landen. Der Server verwendet vorhandene GnuPG-Schlüssel und den GnuPG-Agenten, ohne Passphrasen anzufordern oder Pinentry zu starten. Er prüft die Integrität der entschlüsselten Daten; er authentifiziert damit weder den Absender noch prüft er eine abgetrennte Signatur. Absenderfilter und Zuordnung zu Antwortverläufen beruhen weiter auf der äußeren Originalnachricht.

Bei erkanntem OpenPGP/MIME gibt es kein `html_body`, auch auf ausdrückliche Anfrage nicht. Entschlüsselte Kalenderfelder sind als Text sichtbar. `meeting_urls` bleibt leer, andere Textfelder können trotzdem URLs enthalten. Der Server indexiert, protokolliert und lagert entschlüsselte Inhalte nicht automatisch aus. Ein ausdrücklich angeforderter Anhangsdownload kann eine Klartextdatei schreiben; die üblichen Datei- und Zielrichtlinien gelten weiterhin. Metadatenabfragen, HTTP-Abrufe und Weiterleitungen verwenden keine entschlüsselten Inhalte. Zitieren Sie diese in unverschlüsselten Antworten nur, wenn Sie sie bewusst offenlegen möchten.

## Anhangszugriff auf lokale Dateien {#attachment-access}

Downloads sind standardmäßig deaktiviert. Sie können sie mit `enable_attachment_download = true` oder `MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD=true` freigeben. Ohne `save_path` schreibt der Server in sein Unterverzeichnis `mcp-email-server` im Download-Ordner des Benutzers. Der Dateiname besteht aus einem bereinigten, begrenzten Basisnamen und einem zufälligen Zusatz. Unter Windows verwendet er den registrierten absoluten Downloads-Pfad oder `~/Downloads`; eine Umleitung wird nur auf zulässigem lokalem NTFS akzeptiert. Das Unterverzeichnis wird bei Bedarf privat angelegt, ohne die Rechte des allgemeinen Download-Ordners zu ändern. Das Arbeitsverzeichnis dient nicht als Ausweichziel.

Ein ausdrückliches `save_path` bleibt möglich. Verwenden Sie nach Möglichkeit einen absoluten Pfad; relative Pfade werden gegen das Arbeitsverzeichnis des Serverprozesses aufgelöst und nicht umgeschrieben. Der Server prüft die Eignung des Ziels, bevor er Zugangsdaten auflöst, zum Anbieter verbindet oder MIME dekodiert. Die Obergrenzen betragen 50 MiB für die Rohnachricht und 25 MiB für die dekodierten Anhangsbytes. Unter POSIX prüft der Server Verzeichniskomponenten über fest gehaltene Deskriptoren ohne Symlink-Verfolgung und schreibt zunächst eine private temporäre Datei mit Modus `0600`. Windows prüft Pfadkomponenten über NTFS-Handles und lehnt Reparse Points, Hardlinks und zu weit gefasste Zielrechte ab. Der Server verwendet dann einen atomaren Austausch im selben Verzeichnis und prüft die Identität und Größe der endgültigen Datei. Eine vorhandene private reguläre Datei am exakten Ziel kann ersetzt werden.

Diese Prüfungen verhindern unter anderem, dass ein Anbieterdateiname oder Symlink den Schreibvorgang umlenkt. Sie beschränken einen vertrauenswürdigen Aufrufer aber nicht auf einen festen Ordner. Grenzen Sie mit Betriebssystemrechten ein, wohin der Server schreiben darf, und behandeln Sie heruntergeladene Dateien als nicht vertrauenswürdig.

### Dateien dieses Servers anhängen {#local-attachment-sources}

Neue verwaltete Kataloge sperren lokale Dateianhänge. Öffnen Sie **Einstellungen → Zugriff und Sicherheit → Dateien dieses Servers anhängen** und wählen Sie **Nur erlaubte Verzeichnisse**, um einen dafür vorgesehenen Ordner freizugeben.

Bei einem Upgrade und im Legacy-Modus ohne ausdrückliche Einstellung bleibt der Zugriff auf Pfade ohne Verzeichnisliste möglich. Ein Konto kann die globale Vorgabe nur einschränken. Bei genau einem zulässigen Verzeichnis beginnen relative Pfade dort; bei mehreren ist ein absoluter Pfad erforderlich. Ohne Verzeichnisbeschränkung gilt für relative Pfade das Arbeitsverzeichnis des Servers.

Der Server prüft Berechtigungen und Empfänger vor dem Dateizugriff. Er liest nur reguläre Dateien ohne zusätzliche Hardlinks und folgt keinen symbolischen Links oder Junctions. Windows setzt ein lokales, festes NTFS-Laufwerk voraus. Weitergeleitete und bereits gespeicherte Anhänge bleiben unverändert.

[Dateien dieses Servers anhängen](/configuration/#local-attachment-sources)

## TLS-Zertifikatsprüfung {#tls-certificate-verification}

Lassen Sie für entfernte IMAP- und SMTP-Dienste `verify_ssl = true`. Ohne Zertifikatsprüfung kann eine Gegenstelle oder ein Angreifer im Netz Zugangsdaten und Nachrichten abfangen. Wenn `use_ssl` und `start_ssl` beide `false` sind, gibt es keine TLS-Schicht und `verify_ssl` hat keine Wirkung. Verwenden Sie unverschlüsselte Verbindungen nur zu einer vertrauenswürdigen lokalen Bridge, durch einen verschlüsselten Tunnel oder in einem isolierten Netz. Öffentliche Dienste sollten implizites TLS oder STARTTLS verwenden.

Eine vertrauenswürdige lokale Bridge mit selbstsigniertem Zertifikat kann diese Ausnahme für die konkrete lokale Verbindung benötigen:

```toml
[emails.incoming]
use_ssl = false
start_ssl = true
verify_ssl = false
```

Übernehmen Sie die Ausnahme nicht für entfernte Anbieter. Siehe [Proton Mail Bridge](/de/providers/#proton-mail-bridge).

## Sicherheit der HTTP-Transporte {#http-transport-security}

SSE und Streamable HTTP prüfen standardmäßig die Header `Host` und `Origin`, um das Risiko von DNS-Rebinding zu senken. Für Zugriff über das Netzwerk benötigen Sie zusätzlich passende Authentifizierung, Autorisierung, TLS-Terminierung und Firewall-Regeln. Siehe [Transporte und DNS-Rebinding-Schutz](/de/transports/#dns-rebinding-protection).

## Absenderadressen für den Versand {#outbound-sender-authority}

`allowed_from_addresses` wird über die verwaltete CLI, die lokale Weboberfläche oder die ältere Kontokonfiguration gepflegt, nicht über MCP-Werkzeuge zum Verfassen. Ohne zusätzliche Freigabe gilt nur die primäre Absenderadresse. Geben Sie nur Identitäten frei, die Sie kontrollieren: `*@example.com` erlaubt jede Adresse dieser Domain. Der Server prüft die aufgelöste Adresse und den Anzeigenamen vor SMTP-`DATA` und IMAP-`APPEND` erneut, auch vor einer separaten Kopie in „Gesendet“. Wird die Identität erst nach der SMTP-Annahme entzogen, kann die Kopie ausbleiben; die Zustellung lässt sich dadurch nicht zurückholen. Erweiterter Protokollzugriff ist eine eigenständige, weiter reichende Freigabe.
