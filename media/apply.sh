#!/usr/bin/env bash
# Inserisce creatività (immagini, video) e segnale capofila (custom_label_1) nel feed Meta.
# La variabile della repo MEDIA_LIVE decide DOVE:
#   - vuota / non "true": feed del catalogo di PROVA  docs/test-media/meta_vehicles_test.csv
#                         (il feed vero docs/meta_vehicles.csv resta com'è)
#   - "true":             feed del catalogo VERO      docs/meta_vehicles.csv
set -euo pipefail
BASE="${R2_PUBLIC_URL:-https://pub-789963d65187478cb66a4abf4a1d5786.r2.dev}"
if [ "${MEDIA_LIVE:-}" = "true" ]; then DST=docs/meta_vehicles.csv; else DST=docs/test-media/meta_vehicles_test.csv; fi
mkdir -p "$(dirname "$DST")"
python media/scripts/apply_media.py media-state/feed_raw.csv media-state/clusters.json media-state/manifest.json "$BASE" "$DST"
echo "feed con creatività scritto in $DST"
