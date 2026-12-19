#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if command -v ebook-convert >/dev/null 2>&1; then
  EBOOK_CONVERT=ebook-convert
elif [[ -x /Applications/calibre.app/Contents/MacOS/ebook-convert ]]; then
  EBOOK_CONVERT=/Applications/calibre.app/Contents/MacOS/ebook-convert
else
  echo "ebook-convert not found; install Calibre." >&2
  exit 1
fi
convert() {
  local epub_in="$1"
  local kepub_out="$2"
  local tmp="${kepub_out%.kepub.epub}.kepub"
  "$EBOOK_CONVERT" "$epub_in" "$tmp"
  mv -f "$tmp" "$kepub_out"
}
convert "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah-Vol-1.epub" \
  "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah-Vol-1.kepub.epub"
convert "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah-Vol-2.epub" \
  "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah-Vol-2.kepub.epub"
convert "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah.epub" \
  "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah.kepub.epub"
echo "KEPUB files written in $ROOT"