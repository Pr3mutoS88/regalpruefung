// Erzeugt mit erfundenen Daten Prüfprotokoll, Sammelprotokoll, Prüfplanung, Belastungsschild und Prüfplakette und prüft die PDFs.
// Aufruf: npm test      Braucht python3, Chrome (oder CHROME=/pfad/zu/chrome) und pdftotext, pdfinfo (poppler-utils).
// © 2026 Maximilian Baumbach
import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const root = join(import.meta.dirname, '..'), tmp = mkdtempSync(join(tmpdir(), 'regalpruefung-')), port = 8698, url = `http://127.0.0.1:${port}/`;
const server = spawn('python3', [join(root, 'src/server.py'), '--keep'], {
  stdio: 'ignore', env: { ...process.env, HOME: tmp, RP_PORT: String(port), RP_DATA: join(tmp, 'daten'), RP_EXPORT: join(tmp, 'export') }
});
const chrome = process.env.CHROME || ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find(existsSync);
let browser;
try {
  for (let i = 0; ; i++) {
    if (await fetch(url + 'api/ping').then(r => r.ok, () => false)) break;
    if (i > 60) throw new Error('Dienst startet nicht');
    await new Promise(r => setTimeout(r, 250));
  }
  browser = await chromium.launch({ executablePath: chrome });
  const seite = await browser.newPage(), fehler = [];
  seite.on('pageerror', e => fehler.push(e.message));
  seite.on('console', m => { if (m.type() === 'error') fehler.push(m.text()); });
  await seite.goto(url);
  await seite.waitForFunction(() => window.jspdf?.jsPDF && window.RP_LOCAL && S.loaded.a && S.loaded.p && S.loaded.s);

  const pdfs = await seite.evaluate(async () => {
    const bild = (b, h, unterschrift) => {
      const c = document.createElement('canvas'); c.width = b; c.height = h; const x = c.getContext('2d');
      if (unterschrift) { x.lineWidth = 4; x.beginPath(); x.moveTo(10, h - 20); x.bezierCurveTo(b / 3, 0, b / 2, h, b - 10, 20); x.stroke(); return c.toDataURL('image/png'); }
      x.fillStyle = '#48a'; x.fillRect(0, 0, b, h); x.fillStyle = '#fc0'; x.fillRect(b / 4, h / 4, b / 2, h / 2); return c.toDataURL('image/jpeg');
    };
    const anlage = { id: 'a1', name: 'Palettenregal Süd', betreiber: 'Musterlager GmbH', kundeAdresse: 'Musterstr. 1, 12345 Musterstadt', standort: 'Musterstadt', halle: 'Halle 1', regaltyp: 'Palettenregal', fachlast: '3000', feldlast: '12000', ebenen: '4', createdAt: 1 };
    const pruefung = aid => ({
      id: 'p' + aid, anlageId: aid, datum: '2026-12-01', art: ARTEN[0], pruefer: 'Max Muster', status: 'abgeschlossen', signiertAm: '2026-12-01', runde: 'r1', naechste: '2027-12-01',
      fazit: 'Beispielfazit mit Umlauten äöüß', checks: {}, signatur: bild(400, 120, true), signaturKunde: bild(400, 120, true), signaturKundeName: 'K. Beispiel', signaturKundeAm: '2026-12-01',
      maengel: ['rot', 'gelb', 'gruen'].map((k, i) => ({ id: 'm' + i, nr: i + 1, ampel: k, bauteil: 'Ständer', schaden: 'Verformung', gang: '1', regal: '2', feld: String(i), massnahme: massnahmeFor(k), frist: '2026-12-29', fotos: i ? [] : [{ url: bild(300, 200) }] })),
      messungen: [{ id: 'x', art: 'lot', bezug: '6000', wert: '25', gang: '1' }]
    });
    S.anlagen = [anlage, { ...anlage, id: 'a2', name: 'Fachbodenregal' }];
    S.pruefungen = [pruefung('a1'), pruefung('a2')];
    const base64 = b => new Promise(r => { const l = new FileReader(); l.onload = () => r(l.result.split(',')[1]); l.readAsDataURL(b); });
    const gespeichert = [], aus = {};
    S.downloads = { save: async ({ data }) => { gespeichert.push(data); } };
    window.RP_LOCAL.saveTo = async (ordner, name, daten) => { gespeichert.push(daten); return { path: name }; };
    const export_ = async f => { gespeichert.length = 0; await f(); if (gespeichert.length !== 1) throw new Error(`${gespeichert.length} Dateien statt einer`); return base64(gespeichert[0]); };
    aus.Prüfprotokoll = await base64((await protokollDoc(S.pruefungen[0], anlage)).output('blob'));
    aus.Sammelprotokoll = await base64((await sammelDoc('', 'r1', true)).doc.output('blob'));
    aus.Prüfplanung = await export_(() => planungPdf());
    aus.Belastungsschild = await export_(() => exportSchild(anlage, 'a4', 1));
    aus.Prüfplakette = await export_(() => exportPlaketten([{ a: anlage, p: S.pruefungen[0] }], 'a4', 1, 0));
    return aus;
  });

  const erwartet = {
    Prüfprotokoll: [2, 'Prüfprotokoll Regalinspektion', 'Musterlager GmbH', 'Palettenregal Süd', 'Mängelliste', 'Messprotokoll', 'Prüfpunkte', 'Fotodokumentation', 'Bestätigung'],
    Sammelprotokoll: [3, 'Sammelprotokoll Prüfrunde', 'Palettenregal Süd', 'Fachbodenregal'],
    Prüfplanung: [1, 'Palettenregal Süd', 'Musterlager GmbH'],
    Belastungsschild: [1, 'BELASTUNGSSCHILD', 'Palettenregal Süd'],
    Prüfplakette: [1]
  };
  for (const [name, [seiten, ...texte]] of Object.entries(erwartet)) {
    const datei = join(tmp, 'test.pdf');
    writeFileSync(datei, Buffer.from(pdfs[name], 'base64'));
    const n = +execFileSync('pdfinfo', [datei], { encoding: 'utf8' }).match(/^Pages:\s+(\d+)/m)[1];
    assert.ok(n >= seiten, `${name}: ${n} statt mindestens ${seiten} Seiten`);
    const text = execFileSync('pdftotext', ['-layout', datei, '-'], { encoding: 'utf8' });
    for (const t of texte) assert.ok(text.includes(t), `${name}: „${t}“ fehlt`);
    if (name === 'Prüfprotokoll') {
      const bilder = execFileSync('pdfimages', ['-list', datei], { encoding: 'utf8' }).split('\n').filter(z => /^\s+\d/.test(z)).length;
      assert.ok(bilder >= 3, `Prüfprotokoll: ${bilder} Bilder statt Foto und zwei Unterschriften`);
    }
    console.log(`ok  ${name} (${n} Seiten)`);
  }
  assert.deepEqual(fehler, []);
  console.log('ok  keine Fehler im Browser\n\nAlle Tests bestanden');
} finally {
  await browser?.close();
  server.kill();
  rmSync(tmp, { recursive: true, force: true });
}
