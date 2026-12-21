# OpenTour einrichten (Windows)

Drei Schritte. Kein Kommandozeilen-Befehl zum Abtippen.

Wenn ein Schritt nicht klappt: **einfach weitermachen und es probieren** — die Anwendung sagt
beim Start selbst, was fehlt. Der Abschnitt [Für die IT](#für-die-it) unten ist zum
Weiterleiten gedacht.

---

## 1. Python installieren

<https://www.python.org/downloads/> → **Download Python** → die Datei ausführen.

Im Installationsfenster auf zwei Dinge achten:

* Haken bei **„Add python.exe to PATH"** (unten im ersten Fenster — leicht zu übersehen)
* **„Install for me only"** wählen

Beides zusammen sorgt dafür, dass **keine Administratorrechte gebraucht werden**.

## 2. Docker Desktop installieren

<https://www.docker.com/products/docker-desktop/> → **Download for Windows**.

> **Hierfür werden Administratorrechte gebraucht.** Wenn beim Start der Installation nach einem
> *anderen* Benutzernamen und Passwort gefragt wird, fehlen sie — dann bitte die IT bitten
> (siehe unten). Es ist ein einmaliger Vorgang; im täglichen Betrieb werden nie wieder
> Administratorrechte gebraucht.

Nach der Installation Docker Desktop einmal starten. Unter **Settings → General** den Haken bei
**„Start Docker Desktop when you log in"** setzen — dann steht alles nach dem Anmelden von
selbst bereit.

## 3. Kartenmaterial einbauen

OpenTour routet über einen **vorbereiteten Kartenausschnitt** der eigenen Region. Zwei Wege:

* **Vorbereitet erhalten** (für Arbeitsplätze der empfohlene Weg): Die ZIP-Datei mit dem
  Kartenmaterial in den Programmordner entpacken — dort gibt es bereits einen Ordner `osrm`,
  die Dateien kommen hinein. Wenn Windows fragt, ob ersetzt werden soll: ja.
  **Es wird nichts heruntergeladen und nichts vorberechnet.**

* **Selbst aufbereiten** (dauert je nach Region eine halbe Stunde und braucht mehrere GB
  Arbeitsspeicher): siehe [`README.md`](README.md), Abschnitt „Kartenmaterial".

Anschließend in OpenTour unter **Einstellungen → Kartenmaterial** die Region auswählen und
speichern.

## 4. Starten

Im Ordner `scripts` auf **`start-gui.bat`** doppelklicken.

Beim ersten Mal lädt sie die benötigten Bausteine nach — das dauert ein paar Minuten und
passiert nur einmal. Danach öffnet sich die Anwendung.

**Tipp:** Rechtsklick auf `start-gui.bat` → *Senden an* → *Desktop (Verknüpfung erstellen)*.
Dann reicht künftig ein Doppelklick auf dem Desktop.

---

## Wenn etwas nicht geht

| Meldung | Was zu tun ist |
|---|---|
| **„Python … FEHLT"** | Schritt 1 wurde übersprungen, oder der Haken bei „Add python.exe to PATH" fehlte. Python nochmal installieren, diesmal mit Haken. |
| **„Bausteine liessen sich nicht laden"** | Kein Internet, oder ein Firmen-Proxy blockiert. → Abschnitt „Für die IT". |
| **„Docker … FEHLT"** | Schritt 2 fehlt. Die Anwendung startet trotzdem: Pläne ansehen, umplanen und drucken geht. Nur **Neu berechnen** braucht Docker. |
| **„Docker … installiert, laeuft aber nicht"** | Docker Desktop starten und warten, bis unten links **„Engine running"** steht. |
| **Windows blockiert die Datei** | Rechtsklick → *Eigenschaften* → unten *Zulassen* ankreuzen → *OK*. |
| **Orange Warnung „Kunden außerhalb der Kartenabdeckung"** | Das Kartenmaterial aus Schritt 3 wurde in den falschen Ordner entpackt, oder unter *Einstellungen* ist eine andere Region ausgewählt. |

Ohne Docker Desktop bleibt nur das Neuberechnen gesperrt. Nach einer Umplanung zeichnet die
Karte dann gerade Linien statt der echten Straßen — die Anwendung weist selbst darauf hin.

---

## Für die IT

> Dieser Abschnitt lässt sich unverändert weiterleiten.

Auf dem Arbeitsplatz soll eine lokal laufende Tourenplanung eingerichtet werden. Sie besteht
aus einer Desktop-Anwendung (Python/Qt) und einem lokalen Routing-Dienst. **Es werden keine
Daten an das Internet gesendet**; die Berechnung läuft vollständig auf dem Gerät.

**Gebraucht wird:**

| Was | Wofür | Administratorrechte |
|---|---|---|
| **Docker Desktop** | Der Routing-Dienst (OSRM) und der Optimierer laufen in einem lokalen Container. Der Dienst hört nur auf `localhost`. | **Ja — einmalig zur Installation.** Danach nicht mehr. Der angemeldete Benutzer muss in der Gruppe `docker-users` sein (das Installationsprogramm trägt ihn selbst ein). Docker Desktop richtet WSL2 ein; dafür muss die Virtualisierung im BIOS/UEFI aktiv sein. |
| **Python 3.11+** | Die Bedienoberfläche. | Nein — „Install for me only" installiert ins Benutzerprofil. |
| **Zugriff auf `pypi.org`** | Einmaliges Nachladen der Python-Bausteine (`pip`). Hinter einem Proxy: `HTTPS_PROXY` setzen oder die Pakete einmalig bereitstellen. | Nein |

**Lizenz:** Docker Desktop ist für Unternehmen unterhalb von 250 Mitarbeitern und 10 Mio. USD
Jahresumsatz kostenfrei nutzbar. Falls das nicht zutrifft oder Docker Desktop unerwünscht ist,
ist **Podman Desktop** (Apache 2.0) eine gleichwertige Alternative — dann bitte Rücksprache, es
ist eine kleine Anpassung nötig.

**Falls die Ausführung von Programmen aus dem Benutzerprofil per Richtlinie unterbunden ist**
(AppLocker / Windows Defender Application Control): Bitte um kurze Rückmeldung — dann ist der
Arbeitsplatz für diese Anwendung in der jetzigen Form nicht geeignet, und wir stimmen ein
anderes Vorgehen ab.
