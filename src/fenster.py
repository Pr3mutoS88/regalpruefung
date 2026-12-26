#!/usr/bin/env python3
# Regalprüfung – natives Programmfenster (GTK 3 + WebKitGTK)
# © 2026 Maximilian Baumbach · Alle Rechte vorbehalten
#
# Zeigt die Oberfläche des lokalen Dienstes (127.0.0.1) in einem eigenen
# Linux-Programmfenster – ohne Browser. Rückgabewert 3 = GTK/WebKit fehlt
# (der Starter weicht dann auf einen Browser aus).
import os
import sys

APP_ID = "de.mbaumbach.Regalpruefung"
TITLE = "Regalprüfung"
HERE = os.path.dirname(os.path.realpath(__file__))
PORT = os.environ.get("RP_PORT", "8615")
BASE = f"http://127.0.0.1:{PORT}/"
DATA = os.environ.get("RP_DATA") or os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "regalpruefung")

try:
    import gi
    gi.require_version("Gtk", "3.0")
    try:
        gi.require_version("WebKit2", "4.1")
    except ValueError:
        gi.require_version("WebKit2", "4.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, WebKit2
except (ImportError, ValueError) as e:
    sys.stderr.write(f"GTK/WebKitGTK nicht verfügbar: {e}\n")
    sys.exit(3)

FEHLER_HTML = """<!doctype html><html lang="de"><meta charset="utf-8">
<body style="font-family:sans-serif;background:#f4f5f7;color:#1d232c;display:flex;align-items:center;
justify-content:center;height:100vh;margin:0"><div style="max-width:440px;text-align:center">
<h2>Lokaler Dienst nicht erreichbar</h2>
<p>Die Regalprüfung konnte keine Verbindung zum lokalen Dienst herstellen.</p>
<p><button onclick="location.href='%s'" style="font-size:16px;padding:8px 18px">Erneut versuchen</button></p>
<p style="font-size:12px;color:#667">Protokoll: ~/.local/state/regalpruefung/server.log<br>
© 2026 Maximilian Baumbach · Alle Rechte vorbehalten</p></div></body></html>"""


def eigene_seite(uri):
    return bool(uri) and (uri.startswith(BASE) or uri.startswith("about:"))


def extern_oeffnen(uri):
    try:
        Gio.AppInfo.launch_default_for_uri(uri, None)
    except GLib.Error as e:
        sys.stderr.write(f"Konnte {uri} nicht öffnen: {e.message}\n")


class Fenster(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=TITLE)
        self.set_default_size(1280, 900)
        self.schliessen_ok = False
        # Fenstersymbol direkt aus den mitgelieferten PNGs (unabhängig vom Symbol-Thema)
        symbole = []
        for g in (16, 22, 24, 32, 48, 64, 128, 256):
            p = os.path.join(HERE, "app", "icons", f"regalpruefung-{g}.png")
            if os.path.exists(p):
                try:
                    symbole.append(GdkPixbuf.Pixbuf.new_from_file(p))
                except GLib.Error:
                    pass
        if symbole:
            self.set_icon_list(symbole)
            Gtk.Window.set_default_icon_list(symbole)
        else:
            self.set_icon_name("regalpruefung")

        # Eigener, dauerhafter Speicher (lokale Einstellungen der Oberfläche)
        speicher = os.path.join(DATA, "fenster")
        cache = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "regalpruefung")
        os.makedirs(speicher, exist_ok=True)
        os.makedirs(cache, exist_ok=True)
        mgr = WebKit2.WebsiteDataManager(base_data_directory=speicher, base_cache_directory=cache)
        ctx = WebKit2.WebContext(website_data_manager=mgr)
        ctx.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        try:
            ctx.set_spell_checking_enabled(True)
            ctx.set_spell_checking_languages(["de_DE", "de"])
        except Exception:
            pass

        self.web = WebKit2.WebView.new_with_context(ctx)
        # Hell/Dunkel der Oberfläche auch auf Titelleiste/GTK-Elemente übertragen
        self.gtk_settings = Gtk.Settings.get_default()
        self.dunkel_system = bool(self.gtk_settings.get_property("gtk-application-prefer-dark-theme")) \
            if self.gtk_settings else False
        try:
            ucm = self.web.get_user_content_manager()
            ucm.register_script_message_handler("rpTheme")
            ucm.connect("script-message-received::rpTheme", self.on_theme)
        except Exception as e:
            sys.stderr.write(f"Theme-Kanal nicht verfügbar: {e}\n")
        s = self.web.get_settings()
        s.set_property("enable-developer-extras", bool(os.environ.get("RP_DEVTOOLS")))
        s.set_property("javascript-can-open-windows-automatically", False)
        try:
            s.set_property("enable-back-forward-navigation-gestures", False)
        except TypeError:
            pass
        s.set_property("user-agent", s.get_property("user-agent") + " Regalpruefung-Linux")

        self.web.connect("decide-policy", self.on_policy)
        self.web.connect("load-failed", self.on_fehler)
        self.web.connect("context-menu", self.on_kontext)
        self.web.connect("notify::title", self.on_titel)
        ctx.connect("download-started", self.on_download)

        self.add(self.web)
        self.connect("delete-event", self.on_schliessen)
        self.connect("key-press-event", self.on_taste)
        self.web.load_uri(BASE)
        self.web.grab_focus()

    # Navigation: nur die eigene Oberfläche im Fenster, alles andere extern
    def on_policy(self, web, decision, typ):
        T = WebKit2.PolicyDecisionType
        if typ in (T.NAVIGATION_ACTION, T.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            if typ == T.NEW_WINDOW_ACTION or not eigene_seite(uri):
                decision.ignore()
                if uri and not uri.startswith("about:"):
                    extern_oeffnen(uri)
                return True
        elif typ == T.RESPONSE:
            if not decision.is_mime_type_supported():
                decision.download()
                return True
        return False

    def on_theme(self, _ucm, result):
        try:
            modus = result.get_js_value().to_string()
        except Exception:
            return
        if not self.gtk_settings:
            return
        dunkel = {"dark": True, "light": False}.get(modus, self.dunkel_system)
        self.gtk_settings.set_property("gtk-application-prefer-dark-theme", dunkel)

    def on_download(self, ctx, download):
        ziel = os.environ.get("RP_EXPORT") or os.path.join(GLib.get_user_special_dir(
            GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.expanduser("~/Dokumente"), "Regalprüfung")
        os.makedirs(ziel, exist_ok=True)

        def name(dl, vorschlag):
            pfad = os.path.join(ziel, os.path.basename(vorschlag or "download"))
            stamm, ext = os.path.splitext(pfad)
            i = 2
            while os.path.exists(pfad):
                pfad = f"{stamm} ({i}){ext}"
                i += 1
            dl.set_destination(GLib.filename_to_uri(pfad, None))
            return True
        download.connect("decide-destination", name)

    def on_fehler(self, web, event, uri, err):
        # Abbrüche durch Richtlinie/Download/Benutzer sind kein Verbindungsfehler
        dom = str(getattr(err, "domain", "") or "")
        code = getattr(err, "code", None)
        if "Policy" in dom or "Download" in dom or ("WebKitNetworkError" in dom and code == 302):
            return False
        if eigene_seite(uri) and not uri.startswith("about:"):
            web.load_alternate_html(FEHLER_HTML % BASE, uri, None)
            return True
        return False

    def on_kontext(self, web, menu, event, hit):
        # Browser-typische Einträge (Zurück, Vor, Seite öffnen …) entfernen
        weg = {WebKit2.ContextMenuAction.GO_BACK, WebKit2.ContextMenuAction.GO_FORWARD,
               WebKit2.ContextMenuAction.STOP, WebKit2.ContextMenuAction.OPEN_LINK_IN_NEW_WINDOW,
               WebKit2.ContextMenuAction.OPEN_IMAGE_IN_NEW_WINDOW, WebKit2.ContextMenuAction.DOWNLOAD_LINK_TO_DISK,
               WebKit2.ContextMenuAction.DOWNLOAD_IMAGE_TO_DISK, WebKit2.ContextMenuAction.OPEN_LINK,
               WebKit2.ContextMenuAction.COPY_LINK_TO_CLIPBOARD}
        for item in list(menu.get_items()):
            if item.get_stock_action() in weg:
                menu.remove(item)
        return False

    def on_titel(self, web, _p):
        t = web.get_title() or ""
        self.set_title(t if t.startswith(TITLE) else TITLE)

    def on_taste(self, _w, ev):
        strg = ev.state & Gdk.ModifierType.CONTROL_MASK
        k = Gdk.keyval_name(ev.keyval) or ""
        if strg and k in ("q", "Q", "w", "W"):
            self.close()
        elif (strg and k in ("r", "R")) or k == "F5":
            self.web.reload()
        elif strg and k in ("plus", "equal", "KP_Add"):
            self.web.set_zoom_level(min(self.web.get_zoom_level() + 0.1, 3.0))
        elif strg and k in ("minus", "KP_Subtract"):
            self.web.set_zoom_level(max(self.web.get_zoom_level() - 0.1, 0.5))
        elif strg and k in ("0", "KP_0"):
            self.web.set_zoom_level(1.0)
        elif k == "F11":
            win = self.get_window()
            if win and win.get_state() & Gdk.WindowState.FULLSCREEN:
                self.unfullscreen()
            else:
                self.fullscreen()
        elif strg and k in ("p", "P"):
            WebKit2.PrintOperation.new(self.web).run_dialog(self)
        else:
            return False
        return True

    # Vor dem Schließen das aktive Feld verlassen, damit die letzte Eingabe gespeichert wird
    def on_schliessen(self, *_):
        if self.schliessen_ok:
            return False
        # Erst fragen, ob in einem Formular (Regalanlage, Einstellungen) noch etwas ungespeichert ist
        js = ("try{document.activeElement&&document.activeElement.blur()}catch(e){};"
              "(window.rpUngespeichert&&window.rpUngespeichert())||''")
        try:
            self.web.run_javascript(js, None, self._nach_pruefung, None)
        except Exception:
            self._endgueltig_schliessen()
        return True

    def _nach_pruefung(self, web, result, _daten):
        was = ""
        try:
            was = web.run_javascript_finish(result).get_js_value().to_string() or ""
        except Exception:
            was = ""
        if was in ("", "undefined", "null"):
            self._endgueltig_schliessen()
            return
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.NONE, text="Ungespeicherte Änderungen")
        dlg.format_secondary_text(f"Deine Änderungen ({was}) sind noch nicht gespeichert.")
        dlg.add_buttons("Zurück", Gtk.ResponseType.CANCEL, "Verwerfen", Gtk.ResponseType.REJECT,
                        "Speichern und schließen", Gtk.ResponseType.ACCEPT)
        dlg.set_default_response(Gtk.ResponseType.ACCEPT)
        antwort = dlg.run()
        dlg.destroy()
        if antwort == Gtk.ResponseType.ACCEPT:
            try:
                self.web.run_javascript("window.rpSpeichern&&window.rpSpeichern()", None, None, None)
            except Exception:
                pass
            GLib.timeout_add(1500, self._endgueltig_schliessen)
        elif antwort == Gtk.ResponseType.REJECT:
            self._endgueltig_schliessen()

    def _endgueltig_schliessen(self):
        self.schliessen_ok = True
        GLib.timeout_add(800, self.close)
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.fenster = None

    def do_activate(self):
        # Zweiter Start holt das vorhandene Fenster nach vorn
        if self.fenster is None:
            self.fenster = Fenster(self)
        self.fenster.show_all()
        self.fenster.present()


def main():
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(TITLE)
    Gdk.set_program_class("Regalpruefung")
    return App().run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
