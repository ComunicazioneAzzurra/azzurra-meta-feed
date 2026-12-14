"""Motore automatico delle creatività (Fase B).

Uso:
  python scripts/media_engine.py <meta_vehicles.csv> <clusters.json> --work <cartella_lavoro> --out <cartella_media>
         [--manifest manifest.json] [--only id1,id2] [--limit N] [--shard i/n] [--no-video]

Per ogni auto del feed:
  1. calcola l'"impronta" (foto, prezzo, km, dati, stile, ruolo, versione template). Se è uguale a quella
     del manifest, l'auto si salta: niente lavoro inutile la notte.
  2. scarica le foto DealerK in alta risoluzione, scontorna (rembg IS-Net, gratuito, in locale)
  3. immagini 1:1 e 4:5 per TUTTE le auto (KM0 → stile Promo, usate → Premium)
  4. video v2 9:16 e 4:5 SOLO per le capofila (clusters.json)
  5. scrive i file in <out>/<id>/<impronta>/ e aggiorna il manifest
Un errore su un'auto non ferma le altre: l'auto tiene le creatività della notte prima (o le foto originali).
"""
import argparse
import csv
import hashlib
import json
import shutil
import sys
import time
import traceback
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import angles  # noqa: E402
import render as R  # noqa: E402
import video_v2 as VV  # noqa: E402
from shadow import make_shadow  # noqa: E402

from plan import MAX_PHOTOS_VIDEO, STYLE, fingerprint, in_shard, photos, vehicle  # noqa: E402

IMG_FORMATS = ("1x1", "4x5")
VIDEO_FORMATS = ("4x5", "9x16")    # video[0] = 4:5 (feed), video[1] = 9:16 (Reels/Stories)
UA = {"User-Agent": "Mozilla/5.0 (media-engine)"}


def download(url, dst):
    if dst.exists() and dst.stat().st_size > 0:
        return dst
    last = None
    for u in (url.replace("/800/", "/1600/"), url):      # alta risoluzione, poi quella del feed
        for attempt in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30) as resp:
                    data = resp.read()
                dst.write_bytes(data)
                Image.open(dst).verify()
                return dst
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(1 + attempt)
    raise RuntimeError(f"download fallito {url}: {last}")


def hero_cut(d, urls, session):
    """Prima foto valida (auto intera, non interni) scontornata: serve alle immagini."""
    (d / "orig").mkdir(parents=True, exist_ok=True)
    (d / "cut").mkdir(exist_ok=True)
    for i, u in enumerate(urls[:3]):
        src = download(u, d / "orig" / f"{i:02d}.jpg")
        out = d / "cut" / f"{i:02d}.png"
        if not out.exists():
            im = angles.clean(angles.remove(Image.open(src), session=session))
            im.save(out.with_suffix(".full.png"))
            im.crop(im.getbbox()).save(out)
        if angles.kind(angles.metrics(Image.open(out.with_suffix(".full.png")))) != "scarto":
            return out
    raise ValueError("nessuna foto esterna valida tra le prime 3")


def render_images(v, cut, style, dst_dir, browser):
    clean = cut.with_suffix(".clean.png")
    w, h = R.clean_cutout(cut, clean)
    sh = cut.with_suffix(".shadow.png")
    v["_shadow"] = (sh.as_uri(), make_shadow(clean, sh))
    files = {}
    for fmt in IMG_FORMATS:
        W, H = R.KIT["formats"][fmt]
        body = R.STYLES[style](v, clean.as_uri(), w / h, fmt, W, H)
        doc = (f"<html><head><meta charset='utf-8'><style>{R.CSS.replace('VARW', str(W)).replace('VARH', str(H))}"
               f"</style></head><body>{body}</body></html>")
        tmp = dst_dir / f"_{fmt}.html"
        tmp.write_text(doc, encoding="utf-8")
        page = browser.new_page(viewport={"width": W, "height": H})
        try:
            page.goto(tmp.as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_load_state("networkidle")
            out = dst_dir / f"img_{fmt}.jpg"
            page.screenshot(path=str(out), type="jpeg", quality=90)
        finally:
            page.close()
            tmp.unlink(missing_ok=True)
        files[f"img_{fmt}"] = out.name
    return files


def render_videos(v, d, urls, style, dst_dir, browser, session):
    for i, u in enumerate(urls[:MAX_PHOTOS_VIDEO]):
        download(u, d / "orig" / f"{i:02d}.jpg")
    angles.analyze(d, session)
    VV.DATA2 = d.parent                      # video_v2 legge <DATA2>/<id>/angles.json e cut/
    files = {}
    for fmt in VIDEO_FORMATS:
        html, W, H = VV.build_html(v, fmt, style)
        out = dst_dir / f"video_{fmt}.mp4"
        VV.encode(html, W, H, out, browser)
        files[f"video_{fmt}"] = out.name
    return files


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("feed")
    ap.add_argument("clusters")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--manifest", default=None, help="manifest della notte prima (per saltare le auto invariate)")
    ap.add_argument("--only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--shard")
    ap.add_argument("--no-video", action="store_true")
    a = ap.parse_args(argv)

    from playwright.sync_api import sync_playwright
    from rembg import new_session

    rows = list(csv.DictReader(open(a.feed, encoding="utf-8")))
    clusters = json.load(open(a.clusters, encoding="utf-8"))
    prev = json.load(open(a.manifest, encoding="utf-8")) if a.manifest and Path(a.manifest).exists() else {}
    work, out = Path(a.work).resolve(), Path(a.out).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    todo = []
    for r in rows:
        vid = r["vehicle_id"]
        if a.only and vid not in a.only.split(","):
            continue
        if not in_shard(vid, a.shard):
            continue
        role = clusters.get(vid, {}).get("role", "capofila")
        fp = fingerprint(r, role)
        if prev.get(vid, {}).get("fp") == fp:
            continue
        todo.append((r, role, fp))
    if a.limit:
        todo = todo[: a.limit]
    print(f"{len(rows)} auto nel feed · {len(todo)} da fare", flush=True)

    manifest, errors, stats = {}, [], {"img": 0, "video": 0, "t_img": 0.0, "t_video": 0.0}
    session = new_session("isnet-general-use")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for n, (r, role, fp) in enumerate(todo, 1):
            vid, v = r["vehicle_id"], vehicle(r)
            style = STYLE.get(v["state"], "premium")
            d = work / vid
            dst = out / vid / fp
            dst.mkdir(parents=True, exist_ok=True)
            try:
                urls = photos(r)
                t0 = time.time()
                files = render_images(v, hero_cut(d, urls, session), style, dst, browser)
                stats["img"] += 1
                stats["t_img"] += time.time() - t0
                if role == "capofila" and not a.no_video:
                    t1 = time.time()
                    files.update(render_videos(dict(v), d, urls, style, dst, browser, session))
                    stats["video"] += 1
                    stats["t_video"] += time.time() - t1
                manifest[vid] = {"fp": fp, "role": role, "style": style, "files": files,
                                 "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                print(f"[{n}/{len(todo)}] ok {vid} {v['make']} {v['model']} ({role}, {style}) "
                      f"{time.time() - t0:.0f}s", flush=True)
            except Exception as e:  # noqa: BLE001
                shutil.rmtree(dst, ignore_errors=True)
                # segnato come fallito con la sua impronta: non si riprova ogni notte, solo se l'auto cambia
                manifest[vid] = {"fp": fp, "role": role, "failed": True, "error": f"{type(e).__name__}: {e}"}
                errors.append({"vehicle_id": vid, "error": f"{type(e).__name__}: {e}",
                               "trace": traceback.format_exc(limit=3)})
                print(f"[{n}/{len(todo)}] ERRORE {vid}: {e}", flush=True)
        browser.close()

    json.dump(manifest, open(out / "manifest.part.json", "w", encoding="utf-8"), indent=1)
    json.dump(errors, open(out / "errors.json", "w", encoding="utf-8"), indent=1)
    ti = stats["t_img"] / max(stats["img"], 1)
    tv = stats["t_video"] / max(stats["video"], 1)
    print(f"fatte {len(manifest) - len(errors)} · errori {len(errors)} · immagini {ti:.1f}s/auto · video {tv:.1f}s/capofila")


if __name__ == "__main__":
    main(sys.argv[1:])
