# Regalprüfung

**Regalinspektionen nach DIN EN 15635 professionell durchführen und protokollieren.**

Produktseite: **https://pr3mutos88.github.io/regalpruefung/**

![Übersicht der App (Beispieldaten „Musterlager GmbH“)](docs/img/uebersicht.jpg)

Regalprüfung begleitet die Experteninspektion ortsfester Regalanlagen von Anfang bis Ende:

- **Anlagen und Kunden** – Stammdaten, Belastungsangaben, mehrere Kunden, Kundenübersicht
- **Prüfung** – Checkliste (32 oder 9 Prüfpunkte), Messprotokoll mit Vorwerten, Mängel mit Fotos
- **Ampelbewertung** – Grün / Gelb / Rot nach DIN EN 15635 mit Vorschlag aus dem Messwert
- **Abschluss** – Unterschrift von Prüfer und Betreiber (am Gerät oder Bestätigung „auf Papier“ mit Nachweis)
- **PDF-Protokoll** – kompakt, automatisch abgelegt nach Kunde / Anlage / Jahr, Versand per E-Mail
- **Prüfrunden** – viele Anlagen an einem Tag, Sammelprotokoll mit einer Betreiber-Unterschrift
- **Termine** – Prüfplanung für 12 Monate, Erinnerungen, Kalenderexport
- **Belastungsschild und Prüfplakette** mit QR-Code
- **Datensicherung** – täglich, Zweitsicherung auf USB-Stick/Netzlaufwerk, Komplettsicherung als ZIP

Die App läuft **vollständig lokal** als eigenes Programmfenster (Python, GTK 3, WebKitGTK) – ohne Internet, ohne Konto, ohne Cloud.

## Installieren

Für Linux Mint, Ubuntu und Debian. Die Installationsdatei liegt bei den [Releases](https://github.com/Pr3mutoS88/regalpruefung/releases/latest).

```bash
sudo apt install ./regalpruefung_2.1.1_all.deb
```

Danach starten über **Anwendungsmenü › Büro › Regalprüfung** oder im Terminal mit `regalpruefung`.
Das ausführliche [Handbuch](https://pr3mutos88.github.io/regalpruefung/handbuch.pdf) ist auch in der App erreichbar.

## Aus dem Quellcode bauen

```bash
python3 handbuch/build_handbuch.py   # Handbuch → src/app/handbuch.pdf (optional)
./build-deb.sh                       # → dist/regalpruefung_<Version>_all.deb
```

| Ordner | Inhalt |
| --- | --- |
| `src/` | Programm, wird nach `/opt/regalpruefung` installiert (`server.py`, `fenster.py`, `app/`) |
| `packaging/` | Menüeintrag, AppStream-Daten, Debian-Steuerdateien |
| `handbuch/` | Handbuch-Quelltext, Abbildungen (nur Beispieldaten) und `build_handbuch.py` |
| `docs/` | Produktseite (GitHub Pages) |
| `package.json` | Versionen der PDF-Bibliotheken, damit GitHub bekannte Lücken meldet; liegt dem Paket nicht bei |
| `tests/` | `npm ci --ignore-scripts && npm test`: Bibliotheken unverändert? PDFs mit erfundenen Daten erzeugen und prüfen |

Steht auf `main` eine neue Version, baut GitHub Actions automatisch das Paket und legt Tag und Release mit Installationsdatei und Handbuch an. In Pull Requests wird nur gebaut und geprüft.

## Urheberrecht

© 2026 Maximilian Baumbach · **Alle Rechte vorbehalten.**

Eigentümer und Ersteller von Programm, Skripten, Protokollvorlagen, Handbuch und Produktseite ist **Maximilian Baumbach**.
Das veröffentlichte Programm darf zum privaten Gebrauch genutzt werden. Der Quellcode ist zur Ansicht veröffentlicht; eine weitergehende Lizenz wird nicht erteilt. Vervielfältigung, Weitergabe oder Veränderung – auch auszugsweise – nur mit schriftlicher Zustimmung des Eigentümers.

Ausgenommen sind die enthaltenen Bibliotheken und Schriften Dritter, die unter ihren eigenen Lizenzen stehen – siehe [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Die App fasst die Anforderungen der DIN EN 15635 zusammen und ersetzt weder den Normtext noch die Fachkunde der befähigten Person. Alle Abbildungen zeigen Beispieldaten der fiktiven Firma „Musterlager GmbH“.
