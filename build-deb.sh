#!/usr/bin/env bash
# Regalprüfung – Installationspaket (.deb) bauen
# © 2026 Maximilian Baumbach · Alle Rechte vorbehalten
#
# Aufruf:  ./build-deb.sh            → dist/regalpruefung_<Version>_all.deb
# Benötigt: dpkg-deb, gzip (unter Debian/Ubuntu/Linux Mint vorinstalliert)
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$PWD"

VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' src/server.py)"
APPVER="$(grep -o 'APP_VERSION *= *"[^"]*"' src/app/index.html | head -1 | sed 's/.*"\(.*\)"/\1/')"
if [ -z "$VERSION" ] || [ "$VERSION" != "$APPVER" ]; then
  echo "Fehler: Version in server.py ($VERSION) und app/index.html ($APPVER) stimmen nicht überein." >&2
  exit 1
fi

PKG="$ROOT/build/pkg"
OUT="$ROOT/dist/regalpruefung_${VERSION}_all.deb"
rm -rf "$ROOT/build"
mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" "$PKG/usr/share/applications" \
         "$PKG/usr/share/metainfo" "$PKG/usr/share/doc/regalpruefung" "$ROOT/dist"

# Programm
cp -a src "$PKG/opt/regalpruefung"
find "$PKG/opt/regalpruefung" -name '__pycache__' -prune -exec rm -rf {} +
ln -s /opt/regalpruefung/regalpruefung "$PKG/usr/bin/regalpruefung"

# Menüeintrag, AppStream-Daten
install -m 644 packaging/de.mbaumbach.Regalpruefung.desktop "$PKG/usr/share/applications/"
install -m 644 packaging/de.mbaumbach.Regalpruefung.metainfo.xml "$PKG/usr/share/metainfo/"

# Programmsymbole (unter beiden Namen – der alte Name hält frühere Verknüpfungen gültig)
for g in 16 22 24 32 48 64 128 256 512; do
  d="$PKG/usr/share/icons/hicolor/${g}x${g}/apps"
  mkdir -p "$d"
  install -m 644 "src/app/icons/regalpruefung-$g.png" "$d/regalpruefung.png"
  install -m 644 "src/app/icons/regalpruefung-$g.png" "$d/de.mbaumbach.Regalpruefung.png"
done
d="$PKG/usr/share/icons/hicolor/scalable/apps"
mkdir -p "$d"
install -m 644 src/app/icon.svg "$d/regalpruefung.svg"
install -m 644 src/app/icon.svg "$d/de.mbaumbach.Regalpruefung.svg"

# Dokumentation
install -m 644 packaging/debian/copyright "$PKG/usr/share/doc/regalpruefung/copyright"
ln -s /opt/regalpruefung/app/handbuch.pdf "$PKG/usr/share/doc/regalpruefung/handbuch.pdf"
{
  echo "regalpruefung ($VERSION) stable; urgency=medium"
  echo
  echo "  * Version $VERSION – Änderungen siehe CHANGELOG.md bzw. Handbuch, Anhang C."
  echo
  echo " -- Maximilian Baumbach <noreply@localhost>  $(LC_ALL=C date -R)"
} | gzip -9n > "$PKG/usr/share/doc/regalpruefung/changelog.gz"

# Rechte
find "$PKG" -type d -exec chmod 755 {} +
find "$PKG/opt" -type f -exec chmod 644 {} +
chmod 755 "$PKG/opt/regalpruefung/regalpruefung" "$PKG/opt/regalpruefung/server.py" "$PKG/opt/regalpruefung/fenster.py"

# Steuerdateien
SIZE="$(du -sk --exclude=DEBIAN "$PKG" | cut -f1)"
{
  sed -n '1,/^Maintainer:/p' packaging/debian/control.in | sed '$d'
  echo "Version: $VERSION"
  sed -n '/^Maintainer:/,$p' packaging/debian/control.in | sed -n '1p'
  echo "Installed-Size: $SIZE"
  sed -n '/^Maintainer:/,$p' packaging/debian/control.in | sed '1d'
} > "$PKG/DEBIAN/control"
for s in postinst prerm postrm; do install -m 755 "packaging/debian/$s" "$PKG/DEBIAN/$s"; done

dpkg-deb --root-owner-group -Zxz --build "$PKG" "$OUT" >/dev/null
echo "Fertig: $OUT"
