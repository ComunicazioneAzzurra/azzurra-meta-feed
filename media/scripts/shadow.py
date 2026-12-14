"""Ombra a terra calcolata dalla sagoma dell'auto scontornata.

Al posto di un'ellisse generica si costruiscono 3 strati:
  1. sottoscocca: lo spazio tra il fondo dell'auto e la "linea di terra" che unisce
     i punti di appoggio delle ruote (inviluppo convesso inferiore) è in ombra piena;
  2. contatto: un'ombra stretta e scura dove le gomme toccano terra;
  3. ambiente: un alone morbido e largo attorno alla linea di terra.
Il risultato è un PNG trasparente con padding, da mettere sotto l'auto.
"""
import numpy as np
from PIL import Image
from scipy import ndimage

PAD_X, PAD_TOP, PAD_BOTTOM = 0.30, 0.0, 0.45   # frazioni della larghezza/altezza dell'auto


def _edge_fade(alpha, frac=0.10):
    """Porta l'ombra a zero vicino ai bordi del PNG: niente taglio netto (la "striscia" del riquadro)."""
    h, w = alpha.shape
    def ramp(n):
        k = max(1, int(n * frac))
        r = np.ones(n, np.float32)
        t = np.linspace(0, 1, k, dtype=np.float32)
        r[:k] = t * t * (3 - 2 * t)
        r[-k:] = r[:k][::-1]
        return r
    return alpha * ramp(h)[:, None] * ramp(w)[None, :]


def _lower_hull(xs, ys):
    """Inviluppo convesso 'inferiore' (righe più basse) di punti (x, y-riga)."""
    pts = sorted(zip(xs, ys))
    hull = []
    for p in pts:
        # in coordinate immagine y cresce verso il basso: teniamo la catena con y massima
        while len(hull) >= 2:
            (x1, y1), (x2, y2) = hull[-2], hull[-1]
            if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) >= 0:
                hull.pop()
            else:
                break
        hull.append(p)
    return hull


# variante 8 scelta dall'utente il 13/11: ampia, chiara, senza velo sotto le gomme
SOFT_DEFAULT = dict(opacity=0.42, width=1.15, height=1.20, falloff=1.6, contact=0.0, offset_y=-0.025)


def make_shadow(cut_path, out_path, strength=1.0, style="soft", **params):
    if style == "soft":
        return make_soft_shadow(cut_path, out_path, strength, **params)
    return make_silhouette_shadow(cut_path, out_path, strength)


def make_soft_shadow(cut_path, out_path, strength=1.0, **params):
    """Parametri (vedi SOFT_DEFAULT): opacity = scurezza al centro, width/height = dimensioni dell'ovale,
    falloff = quanto rapidamente svanisce (più basso = più sfumato e largo), contact = velo sotto le gomme
    (0 = assente), offset_y = spostamento verticale in frazione dell'altezza auto (negativo = più in alto)."""
    P = {**SOFT_DEFAULT, **params}
    """Ombra ovale e sfumata (scelta dell'utente il 13/11).

    Un ovale morbido sotto l'impronta dell'auto, inclinato come la linea di terra della foto
    (vista di tre quarti), con dissolvenza gaussiana. In più un velo leggero e molto sfumato
    dove appoggiano le gomme, così l'auto non sembra sospesa.
    """
    im = Image.open(cut_path).convert("RGBA")
    a = np.asarray(im)[:, :, 3] > 128
    H, W = a.shape
    cols = np.where(a.any(axis=0))[0]
    ybot = np.array([H - 1 - np.argmax(a[::-1, x]) for x in cols])
    hull = _lower_hull(cols.tolist(), ybot.tolist())
    hx, hy = map(np.array, zip(*hull))
    yground = np.interp(cols, hx, hy)

    px, pb = int(W * PAD_X), int(H * PAD_BOTTOM)
    CH, CW = H + pb, W + 2 * px
    yy, xx = np.mgrid[0:CH, 0:CW].astype(np.float32)

    # ovale: centro sull'impronta, inclinazione = pendenza della linea di terra
    slope = np.polyfit(cols, yground, 1)[0]
    ang = np.arctan(slope)
    cx = (cols.min() + cols.max()) / 2 + px
    cy = np.interp(cx - px, cols, yground) + H * P["offset_y"]
    rx = (cols.max() - cols.min()) / 2 * P["width"]
    ry = (max((yground.max() - yground.min()) * 0.35, H * 0.05) + H * 0.035) * P["height"]
    dx, dy = xx - cx, yy - cy
    u = (dx * np.cos(ang) + dy * np.sin(ang)) / rx
    v = (-dx * np.sin(ang) + dy * np.cos(ang)) / ry
    d2 = u * u + v * v
    oval = np.exp(-d2 * P["falloff"]) * P["opacity"]               # centro scuro, bordi che svaniscono

    # velo sotto le gomme, molto sfumato
    contact = np.zeros((CH, CW), np.float32)
    band = max(2, int(H * 0.012))
    for x, yb, yg in zip(cols, ybot, yground):
        if yg - yb < H * 0.015:
            contact[int(yg) - band:int(yg) + band, x + px] = 1.0
    contact = np.clip(ndimage.gaussian_filter(contact, (W * 0.006, W * 0.012)) * 2.0, 0, 1) * P["contact"]

    alpha = 1 - (1 - oval) * (1 - contact)
    alpha = np.clip(ndimage.gaussian_filter(alpha, W * 0.004) * strength, 0, 1)
    alpha = _edge_fade(alpha)
    rgba = np.zeros((CH, CW, 4), np.uint8)
    rgba[:, :, :3] = (8, 18, 30)
    rgba[:, :, 3] = (alpha * 255).astype(np.uint8)
    Image.fromarray(rgba).save(out_path)
    return {"pad_x": px / W, "w": CW / W, "h": CH / W}


def make_silhouette_shadow(cut_path, out_path, strength=1.0):
    """Versione precedente: ombra ricavata dalla sagoma (più netta)."""
    im = Image.open(cut_path).convert("RGBA")
    a = np.asarray(im)[:, :, 3] > 128
    H, W = a.shape
    cols = np.where(a.any(axis=0))[0]
    ybot = np.array([H - 1 - np.argmax(a[::-1, x]) for x in cols])

    hull = _lower_hull(cols.tolist(), ybot.tolist())
    hx, hy = zip(*hull)
    yground = np.interp(cols, hx, hy)

    px, pb = int(W * PAD_X), int(H * PAD_BOTTOM)
    CH, CW = H + pb, W + 2 * px
    under = np.zeros((CH, CW), np.float32)
    contact = np.zeros_like(under)
    ambient = np.zeros_like(under)
    band = max(2, int(H * 0.012))
    for x, yb, yg in zip(cols, ybot, yground):
        cx = x + px
        under[int(yb):int(yg) + band, cx] = 1.0                 # spazio sotto la scocca
        if yg - yb < H * 0.015:                                   # qui la ruota tocca terra
            contact[int(yg) - band:int(yg) + band, cx] = 1.0
        ambient[int(yg):int(yg) + band * 2, cx] = 1.0

    # sfocature proporzionali alla dimensione dell'auto
    under = np.clip(ndimage.gaussian_filter(under, W * 0.004) * 1.6, 0, 1) * 0.85
    contact = np.clip(ndimage.gaussian_filter(contact, (W * 0.003, W * 0.006)) * 2.2, 0, 1) * 0.95
    ambient = ndimage.gaussian_filter(ambient, (W * 0.018, W * 0.04))   # più diffusa in orizzontale
    ambient = np.clip(ambient / max(ambient.max(), 1e-6) * 1.3, 0, 1) * 0.55

    alpha = 1 - (1 - np.clip(under, 0, 1)) * (1 - np.clip(contact, 0, 1)) * (1 - np.clip(ambient, 0, 1))
    alpha = np.clip(alpha * strength, 0, 1)
    rgba = np.zeros((CH, CW, 4), np.uint8)
    rgba[:, :, :3] = (8, 18, 30)                                 # quasi nero, leggermente blu
    rgba[:, :, 3] = (alpha * 255).astype(np.uint8)
    Image.fromarray(rgba).save(out_path)
    # geometria per posizionarla: (padding sx in frazione della larghezza, larghezza totale, altezza totale)
    return {"pad_x": px / W, "w": CW / W, "h": CH / W}
