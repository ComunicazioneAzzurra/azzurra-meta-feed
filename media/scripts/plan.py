"""Parti leggere del motore (solo libreria standard): impronta, ripartizione in blocchi, conteggio del lavoro.

Uso nel workflow:  python plan.py <feed_raw.csv> <clusters.json> <manifest.json> [--max-shards 20] [--per-shard 60] [--limit N]
Stampa JSON {"todo": n, "shards": [0, 1, ...], "n": k} da passare alla matrice di GitHub Actions.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

TEMPLATE_VERSION = "v2.2"          # cambiarla quando cambia la grafica → si rifà tutto
STYLE = {"KM 0": "promo", "Usata": "premium"}
MAX_PHOTOS_VIDEO = 10


def vehicle(r):
    """Riga del feed Meta → dati che usano i template."""
    return {"id": r["vehicle_id"], "make": r["make"], "model": r["model"], "trim": r["trim"], "year": r["year"],
            "km": str(int(float(r.get("mileage.value") or 0))), "price": r["price"], "fuel": r["custom_label_3"],
            "gear": r["transmission"], "state": r["custom_label_0"], "prompt_delivery": False}


def photos(r):
    return [r[f"image[{i}].url"] for i in range(20) if r.get(f"image[{i}].url")]


def fingerprint(r, role):
    n = MAX_PHOTOS_VIDEO if role == "capofila" else 3
    key = {"t": TEMPLATE_VERSION, "role": role, "style": STYLE.get(r["custom_label_0"], "premium"),
           "photos": photos(r)[:n],
           **{k: r.get(k, "") for k in ("make", "model", "trim", "year", "mileage.value", "price",
                                        "custom_label_0", "custom_label_3", "transmission")}}
    return hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()[:12]


def in_shard(vid, shard):
    if not shard:
        return True
    i, n = map(int, shard.split("/"))
    return int(hashlib.md5(vid.encode()).hexdigest(), 16) % n == i


def todo(rows, clusters, manifest):
    out = []
    for r in rows:
        vid = r["vehicle_id"]
        role = clusters.get(vid, {}).get("role", "capofila")
        fp = fingerprint(r, role)
        if manifest.get(vid, {}).get("fp") != fp:
            out.append((r, role, fp))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("feed")
    ap.add_argument("clusters")
    ap.add_argument("manifest")
    ap.add_argument("--max-shards", type=int, default=20)
    ap.add_argument("--per-shard", type=int, default=60)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.feed, encoding="utf-8")))
    clusters = json.load(open(a.clusters, encoding="utf-8"))
    manifest = json.load(open(a.manifest, encoding="utf-8")) if Path(a.manifest).exists() else {}
    n_todo = len(todo(rows, clusters, manifest))
    if a.limit:
        n_todo = min(n_todo, a.limit)
    n = max(1, min(a.max_shards, math.ceil(n_todo / a.per_shard))) if n_todo else 0
    print(json.dumps({"todo": n_todo, "n": n, "shards": list(range(n))}))


if __name__ == "__main__":
    main()
