"""Scontorna le foto esterne di un'auto e sceglie 3 angolazioni per il video v2.

Uso: python scripts/angles.py <cartella_dati> <id> [<id> ...]
Legge   <cartella_dati>/<id>/orig/NN.jpg  (foto DealerK in ordine di giro attorno all'auto)
Scrive  <cartella_dati>/<id>/cut/NN.png   (scontorno pulito e ritagliato)
        <cartella_dati>/<id>/angles.json  (metriche + scelta)

Le foto DealerK seguono un giro fisso: anteriore 3/4, (doppione), frontale, 3/4, laterale,
posteriore 3/4, retro... poi dettagli e interni. Uno scatto "auto intera" si riconosce perché
la sagoma non tocca i bordi della foto. Il rapporto larghezza/altezza della sagoma dice
l'angolazione: ~1,1-1,35 frontale/retro, ~1,4-2,0 tre quarti, >2,1 laterale.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from rembg import new_session, remove
from scipy import ndimage

MAX_PHOTOS = 10


def clean(im):
    a = np.array(im.convert("RGBA"))
    mask = a[:, :, 3] > 40
    lab, n = ndimage.label(mask)
    if n > 1:
        sizes = ndimage.sum(mask, lab, range(1, n + 1))
        keep = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s >= sizes.max() * 0.02])
        a[:, :, 3] = np.where(keep, a[:, :, 3], 0)
    return Image.fromarray(a)


def metrics(im):
    a = np.array(im)[:, :, 3] > 40
    H, W = a.shape
    ys, xs = np.nonzero(a)
    if len(xs) == 0:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    m = 0.012
    touches = x0 < W * m or x1 > W * (1 - m) or y0 < H * m or y1 > H * (1 - m)
    w, h = x1 - x0 + 1, y1 - y0 + 1
    rgb = np.array(im)[:, :, :3][a].astype(float)
    dark = float((rgb.mean(1) < 45).mean())  # interni/sedili: quasi tutto scuro
    return {"aspect": round(w / h, 2), "width": round(w / W, 2), "fill": round(a.sum() / (w * h), 2),
            "touches": bool(touches), "dark": round(dark, 2)}


def kind(m):
    if m is None or m["touches"] or m["width"] < 0.35 or m["fill"] < 0.45:
        return "scarto"
    if m["aspect"] < 1.36:
        return "frontale"
    if m["aspect"] > 2.1:
        return "laterale"
    return "3/4"


def similar(a, b):
    """True se due foto sono quasi uguali (il DealerK spesso ripete la prima)."""
    pa = np.asarray(Image.open(a).convert("L").resize((64, 48)), dtype=float)
    pb = np.asarray(Image.open(b).convert("L").resize((64, 48)), dtype=float)
    return np.abs(pa - pb).mean() < 6


def choose(info, orig):
    """Hero = prima foto. Poi un secondo 3/4 (o frontale) e un 3/4 posteriore più avanti nel giro."""
    ok = [i for i in sorted(info) if info[i]["kind"] != "scarto"]
    hero = ok[0]
    # scarta gli scatti molto più scuri della foto principale (interni, sedili)
    ok = [i for i in ok if info[i]["dark"] <= info[hero]["dark"] + 0.35]
    rest = [i for i in ok[1:] if not similar(orig[hero], orig[i])]
    threeq = [i for i in rest if info[i]["kind"] == "3/4"]
    # il 3/4 posteriore è nella seconda metà del giro: prendo l'ultimo 3/4 disponibile
    rear = threeq[-1] if threeq else (rest[-1] if rest else hero)
    mid = [i for i in rest if i < rear and info[i]["kind"] in ("3/4", "frontale")]
    second = mid[0] if mid else (rest[0] if rest else hero)
    return [hero, second, rear]


def analyze(d, session, max_photos=MAX_PHOTOS):
    """Scontorna le foto di <d>/orig, salva <d>/cut e <d>/angles.json, restituisce le 3 angolazioni scelte."""
    d = Path(d)
    (d / "cut").mkdir(exist_ok=True)
    orig = {int(p.stem): p for p in sorted((d / "orig").glob("*.jpg"))[:max_photos]}
    info = {}
    for i, p in orig.items():
        out = d / "cut" / f"{i:02d}.png"
        if not out.exists():
            im = clean(remove(Image.open(p), session=session))
            im.save(out.with_suffix(".full.png"))
            im.crop(im.getbbox()).save(out)
        m = metrics(Image.open(out.with_suffix(".full.png")))
        info[i] = {**(m or {}), "kind": kind(m)}
    if not any(v["kind"] != "scarto" for v in info.values()):
        raise ValueError("nessuna foto esterna dell'auto intera")
    pick = choose(info, orig)
    json.dump({"photos": info, "pick": pick}, open(d / "angles.json", "w"), indent=1)
    return pick, info


def main():
    data = Path(sys.argv[1])
    session = new_session("isnet-general-use")
    for vid in sys.argv[2:]:
        pick, info = analyze(data / vid, session)
        print(vid, "scelte:", pick, {i: info[i]["kind"] + f" {info[i].get('aspect')}" for i in info})


if __name__ == "__main__":
    main()
