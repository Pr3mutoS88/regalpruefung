#!/usr/bin/env python3
"""Regalprüfung – Benutzerhandbuch als PDF bauen.

© 2026 Maximilian Baumbach · Alle Rechte vorbehalten

Aufruf:  python3 handbuch/build_handbuch.py   → src/app/handbuch.pdf
Benötigt: Python 3, node, playwright (pip install playwright && playwright install chromium), pymupdf

Ablauf: Platzhalter füllen (Version/Datum aus der App, Checklisten und Auswahllisten aus app/index.html),
Kapitel nummerieren, PDF drucken, Seitenzahlen der Überschriften ermitteln, Inhaltsverzeichnis
eintragen und erneut drucken. Kopf- und Fußzeile entfallen auf dem Deckblatt.
"""
import base64, html, json, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
HB = ROOT / "handbuch"
OUT = SRC / "app" / "handbuch.pdf"


def app_konstanten():
    s = (SRC / "app" / "index.html").read_text(encoding="utf-8")

    def lit(name):
        i = s.index(f"const {name}=") + len(f"const {name}=")
        dep, j, q = 0, i, None
        while True:
            c = s[j]
            if q:
                if c == "\\":
                    j += 2
                    continue
                if c == q:
                    q = None
            elif c in "\"'`":
                q = c
            elif c in "[{":
                dep += 1
            elif c in "]}":
                dep -= 1
                if dep == 0:
                    return s[i:j + 1]
            j += 1

    namen = ("CHECKS", "KURZ", "BAUTEILE", "REGALTYPEN", "ARTEN")
    js = "const o={" + ",".join(f"{n}:{lit(n)}" for n in namen) + "};console.log(JSON.stringify(o))"
    o = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    version = re.search(r'APP_VERSION="([^"]+)"', s).group(1)
    datum = re.search(r'APP_DATE="([^"]+)"', s).group(1)
    return o, version, datum


def checkliste(gruppen):
    z = ['<table class="cl">']
    for g in gruppen:
        z.append(f'<tr><th colspan="2">{html.escape(g["g"])} · {html.escape(g["t"])}</th></tr>')
        for item in g["items"]:
            z.append(f'<tr><td>{html.escape(item[0].upper())}</td><td>{html.escape(item[1])}</td></tr>')
    z.append("</table>")
    return "\n".join(z)


NUMMERN_JS = r"""
() => {
  let k = 0, u = 0; const toc = [];
  document.querySelectorAll('body > h2, body > h3').forEach((h, i) => {
    if (h.closest('.toc') || h.hasAttribute('data-ohne-nr')) return;
    const titel = h.textContent.trim(); h.id = 'h' + i;
    if (h.tagName === 'H2') {
      const a = h.getAttribute('data-anhang');
      let nr;
      if (a) { nr = 'Anhang ' + a; } else { k += 1; nr = String(k); }
      u = 0;
      h.innerHTML = '<span class="hn">' + nr + '</span>' + h.innerHTML;
      toc.push({ebene: 'k', nr, titel, id: h.id});
    } else {
      if (h.closest('body') && document.querySelector('h2[data-anhang]') &&
          h.compareDocumentPosition(document.querySelector('h2[data-anhang]')) & Node.DOCUMENT_POSITION_PRECEDING) return;
      u += 1; const nr = k + '.' + u;
      h.innerHTML = '<span class="hn">' + nr + '</span>' + h.innerHTML;
      toc.push({ebene: 'u', nr, titel, id: h.id});
    }
  });
  return toc;
}
"""


def toc_html(toc, seiten):
    z = ["<ol>"]
    for e, s in zip(toc, seiten):
        z.append(f'<li class="{e["ebene"]}"><span class="nr">{html.escape(e["nr"])}</span>'
                 f'<span class="t">{html.escape(e["titel"])}</span><span class="dots"></span>'
                 f'<span class="s">{s}</span></li>')
    z.append("</ol>")
    return "\n".join(z)


def main():
    from playwright.sync_api import sync_playwright
    import pymupdf

    o, version, datum = app_konstanten()
    tmp = Path(tempfile.mkdtemp(prefix="handbuch-"))
    shutil.copytree(HB / "bilder", tmp / "bilder")
    shutil.copytree(SRC / "app" / "fonts", tmp / "fonts")
    shutil.copy(SRC / "app" / "icons" / "regalpruefung-256.png", tmp / "icon.png")

    quelle = (HB / "handbuch.html").read_text(encoding="utf-8")
    ers = {
        "{{VERSION}}": version, "{{DATUM}}": datum,
        "{{CHECKLISTE_VOLL}}": checkliste(o["CHECKS"]),
        "{{CHECKLISTE_KURZ}}": checkliste(o["KURZ"]),
        "{{BAUTEILE}}": " · ".join(map(html.escape, o["BAUTEILE"])),
        "{{REGALTYPEN}}": " · ".join(map(html.escape, o["REGALTYPEN"])),
        "{{ARTEN}}": " · ".join(map(html.escape, o["ARTEN"])),
    }
    for a, b in ers.items():
        assert a in quelle, a
        quelle = quelle.replace(a, b)

    plex = base64.b64encode((SRC / "app" / "fonts" / "IBMPlexSans-var.ttf").read_bytes()).decode()
    stil = ("<style>@font-face{font-family:P;src:url(data:font/ttf;base64," + plex + ")}"
            "*{font-family:P,sans-serif}</style>")
    kopf = (stil + '<div style="font-size:7.5pt;color:#5b6573;width:100%;margin:0 18mm 0 20mm;padding-bottom:3pt;'
            'border-bottom:0.6pt solid #d6dbe1;display:flex;justify-content:space-between;margin-top:9mm">'
            '<span><b style="color:#1d232c">Regalprüfung</b> – Benutzerhandbuch</span>'
            f'<span>Version {version} · Stand {datum}</span></div>')
    fuss = (stil + '<div style="font-size:7.5pt;color:#5b6573;width:100%;margin:0 18mm 7mm 20mm;padding-top:3pt;'
            'border-top:0.6pt solid #d6dbe1;display:flex;justify-content:space-between">'
            '<span>© 2026 Maximilian Baumbach · Alle Rechte vorbehalten</span>'
            '<span>Seite <span class="pageNumber"></span> von <span class="totalPages"></span></span></div>')

    def drucken(seite, ziel):
        seite.pdf(path=str(ziel), format="A4", print_background=True, prefer_css_page_size=True,
                  display_header_footer=True, header_template=kopf, footer_template=fuss)

    def seitenzahlen(pdf, toc):
        # Überschriften an Schrift und Größe erkennen (h2 = 22 pt, h3 = 14 pt, Barlow) und der Reihe nach zuordnen
        doc = pymupdf.open(str(pdf))
        norm = lambda t: " ".join(t.replace("\u00a0", " ").split())
        erg, ptr = [], 0
        for nr, page in enumerate(doc, 1):
            for blk in page.get_text("dict")["blocks"]:
                for line in blk.get("lines", []):
                    spans = [sp for sp in line["spans"] if sp["text"].strip()]
                    if not spans or ptr >= len(toc):
                        continue
                    gr = max(sp["size"] for sp in spans)
                    if not any("Barlow" in sp["font"] for sp in spans):
                        continue
                    soll = 22 if toc[ptr]["ebene"] == "k" else 14
                    if abs(gr - soll) > 0.6:
                        continue
                    text = norm("".join(sp["text"] for sp in spans))
                    if text.endswith(norm(toc[ptr]["titel"])):
                        erg.append(nr)
                        ptr += 1
        if ptr < len(toc):
            raise SystemExit(f"Überschrift nicht gefunden: {toc[ptr]['nr']} {toc[ptr]['titel']}")
        return erg, len(doc)

    with sync_playwright() as p:
        b = p.chromium.launch()
        seite = b.new_page()
        q1 = quelle.replace("{{TOC}}", "{{TOCPLATZ}}")
        (tmp / "h.html").write_text(q1, encoding="utf-8")
        seite.goto((tmp / "h.html").as_uri())
        seite.wait_for_load_state("networkidle")
        toc = seite.evaluate(NUMMERN_JS)
        seite.evaluate("t => { const s = document.querySelector('.toc'); s.innerHTML = s.innerHTML.replace('{{TOCPLATZ}}', t); }",
                       toc_html(toc, ["00"] * len(toc)))
        drucken(seite, tmp / "p1.pdf")
        seiten, n1 = seitenzahlen(tmp / "p1.pdf", toc)
        seite.evaluate("t => { const s = document.querySelector('.toc'); s.querySelector('ol').outerHTML = t; }",
                       toc_html(toc, seiten))
        drucken(seite, tmp / "p2.pdf")
        seiten2, n2 = seitenzahlen(tmp / "p2.pdf", toc)
        assert seiten2 == seiten and n1 == n2, "Inhaltsverzeichnis hat sich verschoben"
        b.close()

    doc = pymupdf.open(str(tmp / "p2.pdf"))
    s1 = doc[0]
    r = s1.rect
    s1.draw_rect(pymupdf.Rect(0, 0, r.width, 24 * 72 / 25.4 - 2), color=None, fill=(1, 1, 1))
    s1.draw_rect(pymupdf.Rect(0, r.height - 22 * 72 / 25.4 + 2, r.width, r.height), color=None, fill=(1, 1, 1))
    doc.set_metadata({
        "title": f"Regalprüfung – Benutzerhandbuch, Version {version}",
        "author": "Maximilian Baumbach",
        "subject": "Regalinspektionen nach DIN EN 15635",
        "keywords": "Regalprüfung, DIN EN 15635, Handbuch, Maximilian Baumbach",
        "creator": "Regalprüfung – © 2026 Maximilian Baumbach",
        "producer": "Regalprüfung build_handbuch.py",
    })
    doc.save(str(OUT), garbage=3, deflate=True)
    print(f"Fertig: {OUT} ({len(doc)} Seiten, {len(toc)} Einträge im Inhaltsverzeichnis)")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
