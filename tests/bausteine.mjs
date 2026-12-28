// Prüft, dass die mitgelieferten PDF-Bibliotheken genau den Versionen in package.json entsprechen.
// Aufruf: npm ci --ignore-scripts && node tests/bausteine.mjs
// © 2026 Maximilian Baumbach
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const root = join(import.meta.dirname, '..'), { dependencies } = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));
const paare = [
  ['jspdf', 'dist/jspdf.umd.min.js', 'jspdf.umd.min.js'],
  ['jspdf-autotable', 'dist/jspdf.plugin.autotable.min.js', 'jspdf.plugin.autotable.min.js']
];
let fehler = 0;
for (const [paket, quelle, datei] of paare) {
  const gleich = readFileSync(join(root, 'node_modules', paket, quelle)).equals(readFileSync(join(root, 'src/app/lib', datei)));
  if (gleich) console.log(`ok  src/app/lib/${datei} entspricht ${paket} ${dependencies[paket]}`);
  else { console.error(`FEHLER: src/app/lib/${datei} passt nicht zu ${paket} ${dependencies[paket]}`); fehler++; }
}
process.exit(fehler ? 1 : 0);
