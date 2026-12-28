#!/usr/bin/env python3
# Regalprüfung – lokaler Server für Linux
# © 2026 Maximilian Baumbach · Alle Rechte vorbehalten
#
# Nur Python-Standardbibliothek. Lauscht ausschließlich auf 127.0.0.1 (nur dieser Rechner).
# Daten:   ~/.local/share/regalpruefung/   (db.json, files/, backups/, lokal.json)
# Exporte: ~/Dokumente/Regalprüfung/        (PDF, CSV, Sicherungen)

import json, os, re, sys, time, uuid, shutil, threading, zipfile, subprocess, mimetypes
import hashlib, socket, calendar, base64
from datetime import datetime, date
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

APP_ID = "regalpruefung-mb"
HOST, PORT = "127.0.0.1", int(os.environ.get("RP_PORT", "8615"))
APP_VERSION = "2.1.1"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(APP_DIR, "app")
HOME = os.path.expanduser("~")
DATA_DIR = os.environ.get("RP_DATA") or os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "regalpruefung")
FILES_DIR = os.path.join(DATA_DIR, "files")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
TRASH_DIR = os.path.join(DATA_DIR, "papierkorb")   # unbenutzte Dateien, 60 Tage aufbewahrt
DB_FILE = os.path.join(DATA_DIR, "db.json")
CFG_FILE = os.path.join(DATA_DIR, "lokal.json")
AUTOSTART_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "autostart")
ICON_PNG = os.path.join(APP_DIR, "app", "icons", "regalpruefung-256.png")
STARTER = os.path.join(APP_DIR, "regalpruefung")
RCLONE_REMOTE = "regalpruefung-gdrive"   # nur noch zum Aufräumen alter Installationen (bis v1.21)
SICHERUNG_ORDNER = "Regalprüfung Sicherung"


def export_dir():
    try:
        d = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        d = ""
    if not d or d == HOME:
        for c in ("Dokumente", "Documents"):
            if os.path.isdir(os.path.join(HOME, c)):
                d = os.path.join(HOME, c); break
        else:
            d = HOME
    return os.path.join(d, "Regalprüfung")


EXPORT_DIR = os.environ.get("RP_EXPORT") or export_dir()
LOCK = threading.Lock()
STATE = {"db": None, "version": 0, "last_ping": time.time()}
SEG = re.compile(r"^[A-Za-z0-9_\-.~:@+]{1,200}$")


# ---------- Datenbank (JSON-Datei, atomar geschrieben) ----------
def seed_if_empty():
    os.makedirs(FILES_DIR, exist_ok=True)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    if os.path.exists(DB_FILE):
        return
    seed = os.path.join(APP_DIR, "seed")
    if os.path.exists(os.path.join(seed, "db.json")):
        shutil.copy(os.path.join(seed, "db.json"), DB_FILE)
        sf = os.path.join(seed, "files")
        if os.path.isdir(sf):
            for n in os.listdir(sf):
                shutil.copy(os.path.join(sf, n), os.path.join(FILES_DIR, n))
    else:
        with open(DB_FILE, "w", encoding="utf-8") as f:
            json.dump({"collections": {}}, f)


def _lies_db(pfad):
    with open(pfad, encoding="utf-8") as f:
        db = json.load(f)
    if not isinstance(db, dict) or not isinstance(db.get("collections", {}), dict):
        raise ValueError("keine gültige Datenbank")
    db.setdefault("collections", {})
    return db


def load_db():
    """Datenbank laden. Ist sie beschädigt (z. B. Stromausfall, Platte voll), wird sie beiseitegelegt und
    automatisch aus der neuesten lesbaren Sicherung wiederhergestellt – die App startet trotzdem."""
    try:
        return _lies_db(DB_FILE)
    except (ValueError, UnicodeDecodeError, OSError) as e:
        if isinstance(e, FileNotFoundError):
            raise
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        defekt = os.path.join(DATA_DIR, f"db.json.defekt-{stamp}")
        try:
            shutil.copy(DB_FILE, defekt)
        except OSError:
            pass
        kand = sorted((os.path.join(BACKUP_DIR, n) for n in os.listdir(BACKUP_DIR)
                       if n.endswith(".json") and (n.startswith("db-") or n.startswith("vor-wiederherstellung-"))),
                      key=os.path.getmtime, reverse=True) if os.path.isdir(BACKUP_DIR) else []
        for k in kand:
            try:
                db = _lies_db(k)
            except (ValueError, UnicodeDecodeError, OSError):
                continue
            shutil.copy(k, DB_FILE)
            log(f"Datenbank war beschädigt ({e}); beiseitegelegt als {os.path.basename(defekt)}, wiederhergestellt aus {os.path.basename(k)}")
            try:
                notify("Regalprüfung: Datenbank wiederhergestellt",
                       f"Die Datenbank war beschädigt und wurde aus der Sicherung „{os.path.basename(k)}“ wiederhergestellt. "
                       "Bitte die Eingaben seit dieser Sicherung prüfen.", "critical")
            except Exception:
                pass
            STATE["wiederhergestellt"] = os.path.basename(k)
            return db
        log(f"Datenbank beschädigt und keine lesbare Sicherung gefunden: {e}")
        try:
            notify("Regalprüfung startet nicht: Datenbank beschädigt",
                   f"Es gibt keine lesbare Sicherung im Datenordner. Bitte eine Komplettsicherung bzw. die Zweitsicherung "
                   f"einspielen. Die beschädigte Datei liegt als {os.path.basename(defekt)} im Datenordner.", "critical")
        except Exception:
            pass
        raise


def save_db():
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(STATE["db"], f, ensure_ascii=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, DB_FILE)
    daily_backup()


def daily_backup():
    name = os.path.join(BACKUP_DIR, f"db-{date.today().isoformat()}.json")
    if not os.path.exists(name):
        shutil.copy(DB_FILE, name)
        olds = sorted(n for n in os.listdir(BACKUP_DIR) if n.startswith("db-") and n.endswith(".json"))
        for n in olds[:-60]:
            os.remove(os.path.join(BACKUP_DIR, n))


# ---------- Unterschriften als Dateien (statt Bilddaten in der Datenbank) ----------
SIG_KEYS = ("signatur", "signaturKunde", "signaturBogen", "signaturBild")
DATAURL = re.compile(r"^data:image/(png|jpeg|jpg);base64,(.+)$", re.S)


def blob_pfad(aid):
    """Pfad einer abgelegten Datei – holt sie bei Bedarf aus dem Papierkorb zurück."""
    for d in (FILES_DIR, TRASH_DIR):
        if os.path.isdir(d):
            for n in os.listdir(d):
                if n.split(".")[0] == aid:
                    fp = os.path.join(d, n)
                    if d == TRASH_DIR:
                        ziel = os.path.join(FILES_DIR, n)
                        shutil.move(fp, ziel)
                        os.utime(ziel)
                        log(f"Datei {n} aus dem Papierkorb zurückgeholt")
                        return ziel
                    return fp
    return None


def sig_auslagern(doc):
    """Unterschrift (data:-URL) als Datei ablegen; gleiche Unterschrift = gleiche Datei (Inhalts-Hash).
    Im Dokument bleibt nur der Verweis /_blob/<id>. Gibt die Anzahl der umgestellten Felder zurück."""
    n = 0
    if not isinstance(doc, dict):
        return 0
    for k in SIG_KEYS:
        v = doc.get(k)
        m = DATAURL.match(v) if isinstance(v, str) else None
        if not m:
            continue
        try:
            raw = base64.b64decode(m.group(2))
        except Exception:
            continue
        aid = hashlib.md5(raw).hexdigest()
        if not blob_pfad(aid):
            fp = os.path.join(FILES_DIR, f"{aid}.{'png' if m.group(1) == 'png' else 'jpg'}")
            tmp = fp + ".tmp"
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, fp)
        doc[k] = "/_blob/" + aid
        n += 1
    return n


def sig_migration():
    """Bestand umstellen (beim Start und nach einer Wiederherstellung)."""
    with LOCK:
        n = sum(sig_auslagern(d) for docs in STATE["db"].get("collections", {}).values() for d in docs.values())
        if n:
            STATE["version"] += 1
            save_db()
    if n:
        log(f"{n} Unterschriften als Dateien abgelegt")
    return n


def aufraeumen():
    """Einmal täglich: Dateien ohne Verweis in der Datenbank (älter als 2 Tage) in den Papierkorb verschieben,
    Papierkorb-Dateien nach 60 Tagen löschen (so lange reichen auch die täglichen Datenbank-Sicherungen zurück)."""
    marke = os.path.join(DATA_DIR, ".aufgeraeumt")
    heute = date.today().isoformat()
    try:
        if open(marke).read().strip() == heute:
            return
    except OSError:
        pass
    with LOCK:
        ref = set(re.findall(r"[0-9a-f]{32}", json.dumps(STATE["db"])))
    os.makedirs(TRASH_DIR, exist_ok=True)
    jetzt = time.time(); weg = 0; geloescht = 0
    for n in os.listdir(FILES_DIR):
        fp = os.path.join(FILES_DIR, n)
        if n.split(".")[0] not in ref and os.path.isfile(fp) and jetzt - os.path.getmtime(fp) > 2 * 86400:
            ziel = os.path.join(TRASH_DIR, n)
            shutil.move(fp, ziel)
            os.utime(ziel)
            weg += 1
    for n in os.listdir(TRASH_DIR):
        fp = os.path.join(TRASH_DIR, n)
        if jetzt - os.path.getmtime(fp) > 60 * 86400:
            os.remove(fp)
            geloescht += 1
    with open(marke, "w") as f:
        f.write(heute)
    if weg or geloescht:
        log(f"Aufräumen: {weg} unbenutzte Dateien in den Papierkorb, {geloescht} endgültig gelöscht")


def split_doc(path):
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2 or len(parts) % 2 or not all(SEG.match(p) and p not in (".", "..") for p in parts):
        raise ValueError("ungültiger Pfad")
    return "/".join(parts[:-1]), parts[-1]


def safe_name(n):
    n = os.path.basename(n or "Export")
    n = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', "_", n).strip(". ") or "Export"
    return n[:200]


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    p = os.path.join(folder, name); i = 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{base} ({i}){ext}"); i += 1
    return p


def unterordner(rel):
    """Sicherer Unterordner des Export-Ordners aus „A/B/C“ (keine Ausbrüche, Namen bereinigt)."""
    parts = [safe_name(x) for x in str(rel or "").replace("\\", "/").split("/") if x.strip() and x.strip() not in (".", "..")]
    return os.path.join(EXPORT_DIR, *parts[:6]) if parts else EXPORT_DIR


def in_folder(p, folder):
    """Liegt p (aufgelöst) innerhalb von folder?"""
    try:
        return os.path.commonpath([os.path.realpath(p), os.path.realpath(folder)]) == os.path.realpath(folder)
    except ValueError:
        return False


def open_path(p):
    try:
        subprocess.Popen(["xdg-open", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except Exception:
        return False


def mail_oeffnen(an, betreff, text, anhang):
    """Öffnet das E-Mail-Programm mit Empfänger, Betreff, Text und – wenn möglich – der PDF als Anhang.
    xdg-email (xdg-utils) übergibt den Anhang an Thunderbird, Evolution u. a.; ohne xdg-email nur mailto (ohne Anhang)."""
    from urllib.parse import quote
    if shutil.which("xdg-email"):
        cmd = ["xdg-email", "--utf8", "--subject", betreff, "--body", text]
        if anhang:
            cmd += ["--attach", anhang]
        if an:
            cmd.append(an)
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return {"ok": True, "anhang": bool(anhang)}
        except Exception as e:
            log(f"xdg-email fehlgeschlagen: {e}")
    url = f"mailto:{quote(an or '')}?subject={quote(betreff)}&body={quote(text)}"
    return {"ok": open_path(url), "anhang": False}


# ---------- Einstellungen der Linux-App (lokal.json) ----------
CFG_LOCK = threading.Lock()
DEFAULT_CFG = {
    "offsite": {"enabled": False, "mode": "ordner", "path": "", "keep": 14,
                "last_ok": 0, "last_try": 0, "last_error": "", "last_file": "", "last_hash": "", "last_err_notify": ""},
    "reminder": {"enabled": True, "last": ""},
}


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    try:
        with open(CFG_FILE, encoding="utf-8") as f:
            data = json.load(f)
        for k, v in data.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except FileNotFoundError:
        pass
    except Exception as e:
        log(f"lokal.json nicht lesbar: {e}")
    return cfg


def save_cfg(cfg):
    with CFG_LOCK:
        tmp = CFG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, CFG_FILE)


def update_cfg(fn):
    """Liest lokal.json, wendet fn(cfg) an und speichert (auch für parallele Prozesse)."""
    cfg = load_cfg()
    r = fn(cfg)
    save_cfg(cfg)
    return r if r is not None else cfg


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def notify(title, body, urgency="normal", action=False):
    """Systembenachrichtigung (notify-send). Mit action=True und Klick auf „Öffnen“ startet die App."""
    if not shutil.which("notify-send"):
        log(f"Benachrichtigung (ohne notify-send): {title} – {body}")
        return

    def run():
        base = ["notify-send", "-a", "Regalprüfung", "-u", urgency]
        if os.path.exists(ICON_PNG):
            base += ["-i", ICON_PNG]
        try:
            if action:
                r = subprocess.run(base + ["-A", "open=Regalprüfung öffnen", title, body],
                                   capture_output=True, text=True, timeout=3600)
                if r.returncode == 0:
                    if r.stdout.strip() == "open" and os.path.exists(STARTER):
                        subprocess.Popen([STARTER], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
            subprocess.run(base + [title, body], timeout=10)
        except Exception as e:
            log(f"Benachrichtigung fehlgeschlagen: {e}")
    threading.Thread(target=run, daemon=not action).start()


# ---------- Autostart ----------
def set_autostart(name, enabled, args, comment, delay):
    path = os.path.join(AUTOSTART_DIR, name)
    if not enabled:
        if os.path.exists(path):
            os.remove(path)
        return
    os.makedirs(AUTOSTART_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Regalprüfung – " + comment + "\n"
                f"Comment={comment} – © 2026 Maximilian Baumbach\nTryExec={STARTER}\nExec={STARTER} {args}\n"
                f"Icon={ICON_PNG}\nTerminal=false\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n"
                f"X-GNOME-Autostart-Delay={delay}\n")


def sync_autostart(cfg):
    try:
        set_autostart("regalpruefung-dienst.desktop", False, "", "", 0)      # Tablet-Dienst gibt es nicht mehr
        set_autostart("regalpruefung-erinnerung.desktop", cfg["reminder"]["enabled"], "--erinnern", "Erinnerung an fällige Prüfungen", 60)
    except Exception as e:
        log(f"Autostart konnte nicht eingerichtet werden: {e}")


# ---------- Fälligkeiten (gleiche Regeln wie in der App) ----------
def add_months(d, n):
    y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def due_list(db):
    cols = db.get("collections", {})
    prs = list(cols.get("pruefungen", {}).values())
    out = []
    for aid, a in cols.get("anlagen", {}).items():
        if a.get("status") == "ausser_betrieb" or a.get("beispiel"):
            continue
        ps = sorted((p for p in prs if p.get("anlageId") == aid),
                    key=lambda p: (p.get("datum") or "", p.get("updatedAt") or 0), reverse=True)
        lc = next((p for p in ps if p.get("status") == "abgeschlossen"), None)
        nxt = None
        if lc:
            try:
                nxt = date.fromisoformat(lc.get("naechste")) if lc.get("naechste") else add_months(date.fromisoformat(lc["datum"]), 12)
            except Exception:
                nxt = None
        days = (nxt - date.today()).days if nxt else None
        if nxt is None or days <= 30:
            laeuft = any(p.get("status") != "abgeschlossen" for p in ps)
            out.append({"name": a.get("name") or "Anlage", "datum": nxt.isoformat() if nxt else "", "tage": days, "laeuft": laeuft})
    out.sort(key=lambda x: (x["tage"] if x["tage"] is not None else -99999))
    return out


def remind(force=False):
    cfg = load_cfg()
    today = date.today().isoformat()
    if not force and (not cfg["reminder"]["enabled"] or cfg["reminder"]["last"] == today):
        return False
    db = STATE["db"] if STATE["db"] is not None else load_db()
    due = due_list(db)
    update_cfg(lambda c: c["reminder"].__setitem__("last", today))
    if not due:
        if force:
            notify("Regalprüfung", "Zurzeit ist keine Prüfung fällig.")
        return True
    over = [d for d in due if d["tage"] is not None and d["tage"] < 0]
    never = [d for d in due if d["tage"] is None]
    soon = [d for d in due if d["tage"] is not None and d["tage"] >= 0]
    parts = []
    if over: parts.append(f"{len(over)} überfällig")
    if soon: parts.append(f"{len(soon)} in den nächsten 30 Tagen")
    if never: parts.append(f"{len(never)} noch nie geprüft")
    lines = []
    for d in due[:5]:
        when = "nie geprüft" if d["tage"] is None else (f"seit {-d['tage']} T. überfällig" if d["tage"] < 0 else f"fällig {date.fromisoformat(d['datum']):%d.%m.%Y}")
        lines.append(f"• {d['name']} – {when}" + (" (läuft)" if d["laeuft"] else ""))
    if len(due) > 5:
        lines.append(f"… und {len(due) - 5} weitere")
    notify(f"Regalprüfung: {len(due)} {'Prüfung' if len(due) == 1 else 'Prüfungen'} fällig",
           ", ".join(parts) + "\n" + "\n".join(lines), urgency="critical" if over else "normal", action=True)
    return True


# ---------- Komplettsicherung (ZIP) & Zweitsicherung ----------
def make_zip(target):
    with LOCK:
        dbjson = json.dumps(STATE["db"] if STATE["db"] is not None else load_db(), ensure_ascii=False, indent=1)
        names = sorted(os.listdir(FILES_DIR))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("db.json", dbjson)
        z.writestr("LIESMICH.txt", f"Regalprüfung v{APP_VERSION} – Komplettsicherung vom {datetime.now():%d.%m.%Y %H:%M}\n"
                   "© 2026 Maximilian Baumbach · Alle Rechte vorbehalten\n\n"
                   "Enthält die Datenbank (db.json) und alle Dateien (files/).\n"
                   "Wiederherstellen: In der App unter Einstellungen › Lokale Daten › „Sicherung wiederherstellen“.\n")
        for n in names:
            fp = os.path.join(FILES_DIR, n)
            if os.path.isfile(fp):
                z.write(fp, "files/" + n)


def data_hash():
    h = hashlib.sha256()
    with LOCK:
        db = STATE["db"] if STATE["db"] is not None else load_db()
        h.update(json.dumps(db, sort_keys=True, ensure_ascii=False).encode())
    for n in sorted(os.listdir(FILES_DIR)):
        h.update(n.encode())
    return h.hexdigest()


OFFSITE = {"running": False}


class ZielFehlt(Exception):
    """Sicherungsziel (z. B. USB-Laufwerk) ist gerade nicht verfügbar – kein Fehler im eigentlichen Sinn."""


def _user_mount_bases():
    user = os.environ.get("USER") or os.path.basename(HOME)
    return [f"/media/{user}", f"/run/media/{user}", "/mnt", "/media"]


def ziel_bereit(folder, anlegen=False):
    """Ist der Zielordner verfügbar? Legt ihn nur an, wenn das Laufwerk selbst vorhanden ist."""
    if not folder:
        return False
    if os.path.isdir(folder):
        return os.access(folder, os.W_OK)
    parent = os.path.dirname(folder.rstrip("/"))
    if parent in _user_mount_bases() or not os.path.isdir(parent) or not os.access(parent, os.W_OK):
        return False                     # Laufwerk nicht eingesteckt
    if anlegen:
        os.makedirs(folder, exist_ok=True)
        return True
    return True


def laufwerke():
    """Angeschlossene, beschreibbare Wechsellaufwerke / Netzlaufwerke."""
    out, seen = [], set()
    for base in _user_mount_bases():
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for n in names:
            pth = os.path.join(base, n)
            if pth in seen or not os.path.ismount(pth) or not os.access(pth, os.W_OK):
                continue
            seen.add(pth)
            try:
                frei = shutil.disk_usage(pth).free
            except OSError:
                frei = None
            out.append({"name": n, "path": pth, "frei": frei, "ziel": os.path.join(pth, SICHERUNG_ORDNER)})
    return out


def ordner_waehlen(start):
    """Öffnet den Ordner-Dialog des Desktops (zenity/kdialog). Rückgabe: Pfad, '' (abgebrochen) oder None (kein Dialog)."""
    start = start if start and os.path.isdir(start) else HOME
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", "--title=Ordner für die Zweitsicherung wählen", f"--filename={start.rstrip('/')}/"]
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--getexistingdirectory", start, "--title", "Ordner für die Zweitsicherung wählen"]
    else:
        return None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except Exception:
        return None
    pth = r.stdout.strip() if r.returncode == 0 else ""
    if pth and os.path.ismount(pth):
        pth = os.path.join(pth, SICHERUNG_ORDNER)   # auf Laufwerken einen eigenen Unterordner verwenden
    return pth


def offsite_run(force=False):
    """Erstellt eine Komplettsicherung und legt sie im Zielordner ab. Gibt (ok, Meldung) zurück."""
    if OFFSITE["running"]:
        return False, "Sicherung läuft bereits"
    cfg = load_cfg(); o = cfg["offsite"]
    if not force and not o["enabled"]:
        return False, "Zweitsicherung ist ausgeschaltet"
    folder = o.get("path") or ""
    OFFSITE["running"] = True
    name = f"Regalpruefung_Sicherung_{datetime.now():%Y-%m-%d_%H%M}.zip"
    tmp = os.path.join(BACKUP_DIR, "zweitsicherung.tmp.zip")
    update_cfg(lambda c: c["offsite"].__setitem__("last_try", time.time()))
    try:
        if not folder:
            raise ZielFehlt("Kein Zielordner gewählt")
        if not ziel_bereit(folder, anlegen=True):
            raise ZielFehlt("Sicherungslaufwerk bzw. Zielordner nicht verfügbar")
        hsh = data_hash()
        make_zip(tmp)
        keep = max(3, int(o.get("keep") or 14))
        part = os.path.join(folder, name + ".part")
        try:
            shutil.copyfile(tmp, part)
            os.replace(part, os.path.join(folder, name))
        except OSError:
            try:
                os.remove(part)
            except OSError:
                pass
            if not shutil.which("gio"):
                raise
            subprocess.run(["gio", "copy", tmp, os.path.join(folder, name)], check=True, timeout=1800, capture_output=True)
        files = sorted(f for f in os.listdir(folder) if f.startswith("Regalpruefung_Sicherung_") and f.endswith(".zip"))
        for old in files[:-keep]:
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass

        def ok(c):
            c["offsite"].update({"last_ok": time.time(), "last_error": "", "last_file": name, "last_hash": hsh})
        update_cfg(ok)
        log(f"Zweitsicherung erstellt: {os.path.join(folder, name)}")
        return True, name
    except ZielFehlt as e:
        update_cfg(lambda c: c["offsite"].__setitem__("last_error", ""))
        log(f"Zweitsicherung übersprungen: {e}")
        return False, str(e)
    except Exception as e:
        msg = str(e) or e.__class__.__name__
        today = date.today().isoformat()
        prev = load_cfg()["offsite"].get("last_err_notify")

        def err(c):
            c["offsite"]["last_error"] = msg
            c["offsite"]["last_err_notify"] = today
        update_cfg(err)
        log(f"Zweitsicherung fehlgeschlagen: {msg}")
        if prev != today:
            notify("Regalprüfung: Zweitsicherung fehlgeschlagen", msg, urgency="critical")
        return False, msg
    finally:
        OFFSITE["running"] = False
        try:
            os.remove(tmp)
        except OSError:
            pass


def offsite_due():
    o = load_cfg()["offsite"]
    if not o["enabled"] or OFFSITE["running"] or not ziel_bereit(o.get("path") or ""):
        return False          # aus, läuft schon oder Laufwerk nicht angeschlossen → still abwarten
    now = time.time()
    if o["last_error"] and now - (o["last_try"] or 0) < 3600:
        return False          # nach Fehler höchstens stündlich neu versuchen
    if now - (o["last_ok"] or 0) < 20 * 3600:
        return False          # höchstens einmal am Tag
    return data_hash() != o.get("last_hash")


def migrate_cfg():
    """Aufräumen nach dem Rückbau (v1.22): WLAN-Zugang und Google Drive entfernen."""
    raw = {}
    try:
        with open(CFG_FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        pass
    alt_rclone = (raw.get("offsite") or {}).get("mode") == "rclone"
    if "lan" in raw or alt_rclone:
        def mig(c):
            c.pop("lan", None)
            o = c["offsite"]
            if o.get("mode") != "ordner":
                o.update({"mode": "ordner", "enabled": bool(o.get("path")) and o.get("enabled", False), "last_error": "", "last_hash": ""})
        update_cfg(mig)
        log("Einstellungen bereinigt: WLAN-Zugang und Google-Drive-Sicherung entfernt")
    if shutil.which("rclone"):
        try:
            r = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=15)
            if (RCLONE_REMOTE + ":") in r.stdout.split():
                subprocess.run(["rclone", "config", "delete", RCLONE_REMOTE], capture_output=True, timeout=30)
                log("Google-Drive-Verbindung der Regalprüfung aus rclone entfernt")
        except Exception:
            pass


# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    server_version = "Regalpruefung/1.0"

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    # --- Zugriffsschutz: nur dieser Rechner, nur die eigene Oberfläche ---
    def _host_ok(self):
        # Schutz vor DNS-Rebinding: nur die bekannten lokalen Adressen zulassen
        return (self.headers.get("Host") or "").lower() in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _origin_ok(self):
        # Nur Anfragen der eigenen Oberfläche zulassen (Schutz vor fremden Webseiten)
        o = self.headers.get("Origin")
        return o in (None, f"http://{HOST}:{PORT}", f"http://localhost:{PORT}")

    def _gate(self):
        if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or not self._host_ok():
            self._send(403, {"code": "forbidden", "message": "Unbekannte Adresse"})
            return False
        return True

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 300 * 1024 * 1024:
            raise ValueError("zu groß")
        return self.rfile.read(n) if n else b""

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query); p = unquote(u.path)
        if not self._gate():
            return
        if p == "/api/lokal":
            return self._send(200, lokal_status())
        if p == "/api/ping":
            STATE["last_ping"] = time.time()
            return self._send(200, {"app": APP_ID, "version": STATE["version"], "appVersion": APP_VERSION})
        if p == "/api/col":
            col = q.get("c", [""])[0]
            with LOCK:
                docs = STATE["db"]["collections"].get(col, {})
                return self._send(200, {"version": STATE["version"], "docs": [{"id": k, "data": v} for k, v in docs.items()]})
        if p == "/api/doc":
            try:
                col, i = split_doc(q.get("p", [""])[0])
            except ValueError as e:
                return self._send(400, {"code": "invalid_argument", "message": str(e)})
            with LOCK:
                d = STATE["db"]["collections"].get(col, {}).get(i)
            return self._send(200, {"exists": d is not None, "data": d})
        if p == "/api/info":
            return self._send(200, {"data": DATA_DIR, "export": EXPORT_DIR, "files": len(os.listdir(FILES_DIR)), "version": APP_VERSION})
        if p == "/api/assets":
            items = []
            for n in sorted(os.listdir(FILES_DIR)):
                fp = os.path.join(FILES_DIR, n)
                items.append({"id": n.split(".")[0], "url": "/_blob/" + n.split(".")[0], "sizeBytes": os.path.getsize(fp)})
            return self._send(200, {"assets": items, "usage": {"files": len(items)}})
        if p.startswith("/_blob/"):
            aid = p[7:]
            if not re.match(r"^[0-9a-f]{32}$", aid):
                return self._send(404, "nicht gefunden", "text/plain")
            fp = blob_pfad(aid)
            if fp:
                ct = mimetypes.guess_type(fp)[0] or "application/octet-stream"
                with open(fp, "rb") as f:
                    return self._send(200, f.read(), ct, {"Cache-Control": "private, max-age=31536000, immutable"})
            return self._send(404, "nicht gefunden", "text/plain")
        # statische Dateien
        rel = "index.html" if p in ("/", "") else p.lstrip("/")
        fp = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not fp.startswith(WEB_DIR) or not os.path.isfile(fp):
            return self._send(404, "nicht gefunden", "text/plain")
        ct = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        if fp.endswith(".js"): ct = "text/javascript; charset=utf-8"
        if fp.endswith(".html"): ct = "text/html; charset=utf-8"
        with open(fp, "rb") as f:
            return self._send(200, f.read(), ct)

    def do_PUT(self):
        if not self._gate():
            return
        if not self._origin_ok():
            return self._send(403, {"code": "forbidden"})
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path != "/api/doc":
            return self._send(404, {"code": "not_found"})
        try:
            col, i = split_doc(q.get("p", [""])[0])
            data = json.loads(self._body() or b"{}")
            if not isinstance(data, dict):
                raise ValueError("Dokument muss ein Objekt sein")
        except ValueError as e:
            return self._send(400, {"code": "invalid_argument", "message": str(e)})
        try:
            sig_auslagern(data)
        except OSError as e:
            log(f"Unterschrift konnte nicht als Datei abgelegt werden: {e}")
        with LOCK:
            STATE["db"]["collections"].setdefault(col, {})[i] = data
            STATE["version"] += 1
            save_db()
            v = STATE["version"]
        return self._send(200, {"ok": True, "version": v})

    def do_DELETE(self):
        if not self._gate():
            return
        if not self._origin_ok():
            return self._send(403, {"code": "forbidden"})
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/api/doc":
            try:
                col, i = split_doc(q.get("p", [""])[0])
            except ValueError as e:
                return self._send(400, {"code": "invalid_argument", "message": str(e)})
            with LOCK:
                STATE["db"]["collections"].get(col, {}).pop(i, None)
                STATE["version"] += 1
                save_db()
                v = STATE["version"]
            return self._send(200, {"ok": True, "version": v})
        if u.path.startswith("/api/assets/"):
            aid = u.path.rsplit("/", 1)[1]
            if not re.match(r"^[0-9a-f]{32}$", aid):
                return self._send(400, {"code": "invalid_argument"})
            gone = False
            for n in os.listdir(FILES_DIR):
                if n.split(".")[0] == aid:
                    os.makedirs(os.path.join(BACKUP_DIR, "geloeschte-dateien"), exist_ok=True)
                    shutil.move(os.path.join(FILES_DIR, n), os.path.join(BACKUP_DIR, "geloeschte-dateien", n)); gone = True
            return self._send(200, {"deleted": gone})
        return self._send(404, {"code": "not_found"})

    def do_POST(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if not self._gate():
            return
        if not self._origin_ok():
            return self._send(403, {"code": "forbidden"})
        if u.path.startswith("/api/lokal"):
            return self._lokal(u.path)
        try:
            if u.path == "/api/assets":
                ct = (self.headers.get("Content-Type") or "application/octet-stream").split(";")[0]
                ext = mimetypes.guess_extension(ct) or ".bin"
                if ext == ".jpe": ext = ".jpg"
                aid = uuid.uuid4().hex
                data = self._body()
                with open(os.path.join(FILES_DIR, aid + ext), "wb") as f:
                    f.write(data)
                return self._send(200, {"id": aid, "url": "/_blob/" + aid, "sizeBytes": len(data), "contentType": ct})
            if u.path == "/api/save":
                folder = unterordner(q.get("ordner", [""])[0])
                os.makedirs(folder, exist_ok=True)
                name = safe_name(q.get("name", ["Export"])[0])
                target = os.path.join(folder, name) if q.get("ueberschreiben", [""])[0] == "1" else unique_path(folder, name)
                tmp = target + ".part"
                with open(tmp, "wb") as f:
                    f.write(self._body())
                os.replace(tmp, target)
                return self._send(200, {"status": "saved", "path": target, "folder": folder})
            if u.path == "/api/open":
                what = q.get("what", ["export"])[0]
                p = q.get("path", [""])[0]
                if what == "file" and p and os.path.exists(p) and in_folder(p, EXPORT_DIR):
                    target = p
                elif what == "handbuch":
                    target = os.path.join(APP_DIR, "app", "handbuch.pdf")
                    if not os.path.exists(target):
                        return self._send(404, {"error": "Handbuch nicht gefunden"})
                    return self._send(200, {"ok": open_path(target)})
                elif what == "ordner":
                    target = unterordner(q.get("ordner", [""])[0])
                    os.makedirs(target, exist_ok=True)
                else:
                    target = {"data": DATA_DIR, "backups": BACKUP_DIR}.get(what, EXPORT_DIR)
                os.makedirs(target if os.path.isdir(target) or not os.path.splitext(target)[1] else os.path.dirname(target), exist_ok=True)
                return self._send(200, {"ok": open_path(target)})
            if u.path == "/api/mail":
                try:
                    d = json.loads(self._body() or b"{}")
                except ValueError:
                    return self._send(400, {"error": "ungültige Anfrage"})
                an = re.sub(r"[^\w.@+\-,; ]", "", str(d.get("an", "")))[:300]
                pfad = str(d.get("pfad", ""))
                if pfad and not (os.path.isfile(pfad) and in_folder(pfad, EXPORT_DIR)):
                    return self._send(400, {"error": "Anhang nicht im Export-Ordner"})
                return self._send(200, mail_oeffnen(an, str(d.get("betreff", ""))[:300], str(d.get("text", ""))[:5000], pfad))
            if u.path == "/api/quit":
                threading.Timer(0.3, lambda: os._exit(0)).start()
                return self._send(200, {"ok": True})
            if u.path == "/api/backup":
                os.makedirs(EXPORT_DIR, exist_ok=True)
                target = unique_path(EXPORT_DIR, f"Regalpruefung_Komplettsicherung_{date.today().isoformat()}.zip")
                make_zip(target)
                return self._send(200, {"status": "saved", "path": target, "folder": EXPORT_DIR})
            if u.path == "/api/restore":
                raw = self._body()
                tmpzip = os.path.join(DATA_DIR, "restore.tmp.zip")
                with open(tmpzip, "wb") as f:
                    f.write(raw)
                try:
                    with zipfile.ZipFile(tmpzip) as z:
                        db = json.loads(z.read("db.json"))
                        if not isinstance(db.get("collections"), dict):
                            raise ValueError("keine gültige Sicherung der Regalprüfung")
                        cols = db["collections"]
                        info = {"anlagen": len(cols.get("anlagen") or {}), "pruefungen": len(cols.get("pruefungen") or {}),
                                "dateien": sum(1 for n in z.namelist() if n.startswith("files/") and not n.endswith("/")),
                                "erstellt": ""}
                        try:
                            m = re.search(r"Komplettsicherung vom ([0-9.]+ [0-9:]+)", z.read("LIESMICH.txt").decode("utf-8", "replace"))
                            info["erstellt"] = m.group(1) if m else ""
                        except KeyError:
                            pass
                        if not info["anlagen"] and not info["pruefungen"]:
                            raise ValueError("Die Sicherung enthält keine Anlagen und keine Prüfungen – nicht eingespielt.")
                        if q.get("pruefen", [""])[0] == "1":
                            return self._send(200, dict(info, ok=True, vorschau=True))
                        with LOCK:
                            # aktuellen Stand vorher sichern
                            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
                            shutil.copy(DB_FILE, os.path.join(BACKUP_DIR, f"vor-wiederherstellung-{stamp}.json"))
                            for n in z.namelist():
                                if n.startswith("files/") and not n.endswith("/"):
                                    fn = os.path.basename(n)
                                    if re.match(r"^[0-9a-f]{32}(\.[a-z0-9]+)?$", fn):
                                        with open(os.path.join(FILES_DIR, fn), "wb") as f:
                                            f.write(z.read(n))
                            STATE["db"] = db
                            STATE["version"] += 1
                            save_db()
                    sig_migration()
                finally:
                    os.remove(tmpzip)
                return self._send(200, {"ok": True})
        except (ValueError, KeyError, zipfile.BadZipFile) as e:
            return self._send(400, {"code": "invalid_argument", "message": str(e)})
        return self._send(404, {"code": "not_found"})

    def _json(self):
        try:
            d = json.loads(self._body() or b"{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def _lokal(self, path):
        d = self._json()
        if path == "/api/lokal/offsite":
            def up(c):
                o = c["offsite"]
                if "enabled" in d: o["enabled"] = bool(d["enabled"])
                if "path" in d: o["path"] = os.path.expanduser(str(d["path"]).strip()).rstrip("/") or ""
                if "keep" in d:
                    try: o["keep"] = max(3, min(365, int(d["keep"])))
                    except (TypeError, ValueError): pass
                o["mode"] = "ordner"; o["last_error"] = ""
            update_cfg(up)
            return self._send(200, {"ok": True})
        if path == "/api/lokal/ordner-waehlen":
            pth = ordner_waehlen(load_cfg()["offsite"].get("path"))
            if pth is None:
                return self._send(400, {"code": "unavailable", "message": "Kein Auswahldialog verfügbar – bitte den Pfad eintragen."})
            if pth:
                update_cfg(lambda c: c["offsite"].update({"path": pth, "enabled": True, "mode": "ordner", "last_error": ""}))
            return self._send(200, {"ok": True, "path": pth})
        if path == "/api/lokal/offsite/run":
            ok, msg = offsite_run(force=True)
            return self._send(200, {"ok": ok, "message": msg})
        if path == "/api/lokal/reminder":
            cfg = update_cfg(lambda c: c["reminder"].__setitem__("enabled", bool(d.get("enabled"))))
            sync_autostart(cfg or load_cfg())
            return self._send(200, {"ok": True})
        if path == "/api/lokal/remind-now":
            remind(force=True)
            return self._send(200, {"ok": True})
        return self._send(404, {"code": "not_found"})


def lokal_status():
    cfg = load_cfg(); o = cfg["offsite"]
    ziel = o.get("path") or ""
    return {
        "version": APP_VERSION, "data": DATA_DIR, "export": EXPORT_DIR, "files": len(os.listdir(FILES_DIR)),
        "wiederhergestellt": STATE.get("wiederhergestellt", ""),
        "offsite": dict({k: o.get(k) for k in ("enabled", "path", "keep", "last_ok", "last_try", "last_error", "last_file")},
                        running=OFFSITE["running"], bereit=ziel_bereit(ziel), laufwerke=laufwerke(),
                        dialog=bool(shutil.which("zenity") or shutil.which("kdialog")),
                        pending=bool(o["enabled"] and data_hash() != o.get("last_hash"))),
        "reminder": {"enabled": cfg["reminder"]["enabled"], "last": cfg["reminder"]["last"],
                     "notifySend": bool(shutil.which("notify-send")), "due": len(due_list(STATE["db"] or {}))},
    }


def idle_watch(limit):
    # Server beendet sich, wenn die Oberfläche länger als `limit` Sekunden geschlossen ist.
    while True:
        time.sleep(30)
        if time.time() - STATE["last_ping"] > limit and not OFFSITE["running"]:
            os._exit(0)


def background_jobs():
    # Erinnerung (ab 8 Uhr, einmal täglich) und tägliche Zweitsicherung
    time.sleep(20)
    while True:
        try:
            aufraeumen()
        except Exception as e:
            log(f"Aufräumen: {e}")
        try:
            if datetime.now().hour >= 8:
                remind()
            if offsite_due():
                offsite_run()
        except Exception as e:
            log(f"Hintergrundaufgabe: {e}")
        time.sleep(120)       # alle 2 Minuten: so wird kurz nach dem Einstecken des Laufwerks gesichert


def main():
    seed_if_empty()
    STATE["db"] = load_db()
    try:
        daily_backup()   # Tagessicherung gleich beim Start – so gibt es immer eine lesbare Sicherung
    except OSError as e:
        log(f"Tagessicherung beim Start nicht möglich: {e}")
    migrate_cfg()
    cfg = load_cfg()
    if "--erinnern" in sys.argv:
        # Anmelde-Erinnerung: Benachrichtigung + ggf. fällige Zweitsicherung, dann Ende
        remind()
        try:
            socket.create_connection((HOST, PORT), timeout=1).close()
            dienst_laeuft = True
        except OSError:
            dienst_laeuft = False
        if not dienst_laeuft and offsite_due():
            offsite_run()
        return
    sync_autostart(cfg)
    try:
        sig_migration()
    except Exception as e:
        log(f"Umstellung der Unterschriften: {e}")
    ThreadingHTTPServer.allow_reuse_address = True
    ThreadingHTTPServer.request_queue_size = 128      # viele gleichzeitige Anfragen (Fotos, Abfrage, Speichern) nicht abweisen
    ThreadingHTTPServer.daemon_threads = True
    srv = ThreadingHTTPServer((HOST, PORT), H)
    threading.Thread(target=background_jobs, daemon=True).start()
    if "--keep" not in sys.argv:
        threading.Thread(target=idle_watch, args=(int(os.environ.get("RP_IDLE", "900")),), daemon=True).start()
    log(f"Regalprüfung v{APP_VERSION} läuft auf http://{HOST}:{PORT}  ·  Daten: {DATA_DIR}  ·  Exporte: {EXPORT_DIR}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
