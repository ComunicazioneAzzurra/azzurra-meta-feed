"""Unisce i manifest parziali dei blocchi paralleli in media-state/manifest.json.

Uso: python merge.py <feed_raw.csv> <manifest.json> <cartella_parti>
Tiene solo le auto ancora nel feed (le vendute escono), aggiorna quelle rifatte stanotte.
"""
import csv
import json
import sys
from pathlib import Path

feed, man_path, parts = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
ids = {r["vehicle_id"] for r in csv.DictReader(open(feed, encoding="utf-8"))}
manifest = json.load(open(man_path, encoding="utf-8")) if man_path.exists() else {}
new, errors = 0, 0
for p in sorted(parts.rglob("manifest.part.json")):
    for vid, m in json.load(open(p, encoding="utf-8")).items():
        manifest[vid] = m
        new += 1
        errors += bool(m.get("failed"))
manifest = {vid: m for vid, m in sorted(manifest.items()) if vid in ids}
man_path.parent.mkdir(parents=True, exist_ok=True)
json.dump(manifest, open(man_path, "w", encoding="utf-8"), indent=0, sort_keys=True)
ok = sum(1 for m in manifest.values() if not m.get("failed"))
print(f"manifest: {len(manifest)} auto ({ok} con creatività) · stanotte {new} elaborate, {errors} non riuscite")
