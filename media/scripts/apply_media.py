"""Unisce creatività e segnale capofila nel feed principale Meta (piano B: il catalogo Veicoli non ha feed supplementari).

Uso: python scripts/apply_media.py <meta_vehicles.csv> <clusters.json> <manifest.json> <base_url> <uscita.csv>

Per ogni auto:
  - custom_label_1 = "capofila" | "gemella"   (prima: fascia di prezzo, non usata dalle campagne)
  - se ha creatività nel manifest: image[0] = 1:1, image[1] = 4:5, poi le foto originali
    (max 10 immagini se c'è il video, perché Meta conta immagini + video insieme fino a 20)
  - video[0] = 4:5 (feed), video[1] = 9:16 (Reels/Stories), solo per le capofila
  - se l'auto non ha (ancora) creatività resta com'è: foto originali
I file stanno su R2: <base_url>/<id>/<impronta>/<file>. L'impronta nel percorso cambia quando cambia la
creatività, così Meta scarica subito la versione nuova (niente cache vecchie).
"""
import csv
import json
import sys
from pathlib import Path

MAX_IMAGES, MAX_IMAGES_WITH_VIDEO = 20, 10
VIDEO_COLS = ["video[0].url", "video[1].url"]


def apply(rows, clusters, manifest, base_url):
    base_url = base_url.rstrip("/")
    out, n_media, n_video = [], 0, 0
    for r in rows:
        r = dict(r)
        vid = r["vehicle_id"]
        r["custom_label_1"] = clusters.get(vid, {}).get("role", "capofila")
        m = manifest.get(vid)
        if m and m.get("failed"):
            m = None                       # creatività non riuscita: restano le foto originali
        r.update({c: "" for c in VIDEO_COLS})
        if m:
            url = lambda f: f"{base_url}/{vid}/{m['fp']}/{f}"  # noqa: E731
            originals = [r[f"image[{i}].url"] for i in range(MAX_IMAGES) if r.get(f"image[{i}].url")]
            creatives = [url(m["files"][k]) for k in ("img_1x1", "img_4x5") if k in m["files"]]
            videos = [url(m["files"][k]) for k in ("video_4x5", "video_9x16") if k in m["files"]]
            limit = MAX_IMAGES_WITH_VIDEO if videos else MAX_IMAGES
            imgs = (creatives + originals)[:limit]
            for i in range(MAX_IMAGES):
                r[f"image[{i}].url"] = imgs[i] if i < len(imgs) else ""
            for c, u in zip(VIDEO_COLS, videos):
                r[c] = u
            n_media += 1
            n_video += bool(videos)
        out.append(r)
    return out, n_media, n_video


def main(feed, clusters_path, manifest_path, base_url, dst):
    rows = list(csv.DictReader(open(feed, encoding="utf-8")))
    clusters = json.load(open(clusters_path, encoding="utf-8"))
    manifest = json.load(open(manifest_path, encoding="utf-8")) if Path(manifest_path).exists() else {}
    out, n_media, n_video = apply(rows, clusters, manifest, base_url)
    cols = list(rows[0].keys()) + [c for c in VIDEO_COLS if c not in rows[0]]
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out)
    print(f"{len(out)} auto · {n_media} con creatività · {n_video} con video")


if __name__ == "__main__":
    main(*sys.argv[1:6])
