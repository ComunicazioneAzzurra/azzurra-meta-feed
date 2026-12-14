"""Compone le creatività: auto scontornata + grafica di brand, in 3 stili × 3 formati.

Uso: python scripts/render.py <modello_scontorno>
Template in HTML/CSS e screenshot con Playwright (Chromium headless).
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).parent))
from shadow import make_shadow  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "out"
KIT = json.load(open(ROOT / "brand_kit.json", encoding="utf-8"))
C = KIT["colors"]
LOGO = (ROOT / KIT["logo"]).read_text(encoding="utf-8")
FUEL = {"Ibrida": "Ibrida", "Benzina": "Benzina", "Diesel": "Diesel",
        "Elettrica": "Elettrica", "Ibrida plug-in": "Plug-in", "Benzina/GPL": "GPL"}
GEAR = {"MANUAL": "Manuale", "AUTOMATIC": "Automatico"}


def clean_cutout(src, dst):
    """Tiene solo la sagoma principale (toglie macchie staccate) e ritaglia."""
    im = Image.open(src).convert("RGBA")
    a = np.array(im)
    mask = a[:, :, 3] > 40
    lab, n = ndimage.label(mask)
    if n > 1:
        sizes = ndimage.sum(mask, lab, range(1, n + 1))
        keep = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s >= sizes.max() * 0.02])
        a[:, :, 3] = np.where(keep, a[:, :, 3], 0)
    out = Image.fromarray(a)
    out.crop(out.getbbox()).save(dst)
    return out.size


def euro(price):
    v = float(price.split()[0])
    return f'<span style="white-space:nowrap">€&nbsp;{v:,.0f}</span>'.replace(",", ".")


def fuel_label(v):
    """Etichetta carburante. Il feed marca come plug-in anche le mild hybrid 'e-hybrid mhev': qui si corregge."""
    if "mhev" in v["trim"].lower() or "mild" in v["trim"].lower():
        return "Ibrida"
    return FUEL.get(v["fuel"], v["fuel"])


def km_txt(km):
    km = int(km or 0)
    return "0 km" if km < 100 else f"{km:,} km".replace(",", ".")


CSS = """
@import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@500;700;800;900&family=Inter:wght@400;500;600&display=block');
*{margin:0;padding:0;box-sizing:border-box}
body{width:VARWpx;height:VARHpx;overflow:hidden;font-family:Inter,sans-serif}
.c{position:relative;width:100%;height:100%;overflow:hidden}
.logo svg{width:100%;height:auto;display:block}
.logo.white .cls-2,.logo.white path[style*="#002c58"]{fill:#fff!important}
.car{position:absolute;left:50%;transform:translateX(-50%);z-index:3}
.car img{width:100%;display:block}
.shadow{position:absolute;left:50%;transform:translateX(-50%);z-index:2;border-radius:50%;
  background:radial-gradient(ellipse at center,rgba(0,0,0,.45) 0%,rgba(0,0,0,.18) 45%,rgba(0,0,0,0) 70%)}
.t{font-family:Montserrat,sans-serif}
.chips{display:flex;gap:14px;flex-wrap:wrap}
.chip{font-family:Inter;font-weight:600;font-size:24px;padding:9px 18px;border-radius:999px;white-space:nowrap}
.badge{font-family:Montserrat;font-weight:900;letter-spacing:.02em;text-transform:uppercase}
.foot{font-size:22px;opacity:.75}
"""


# Grana finissima sopra lo sfondo (sotto auto e testi): evita le "bande" visibili nelle sfumature dopo la compressione JPEG
GRAIN = ('<div style="position:absolute;inset:0;z-index:0;opacity:.05;pointer-events:none;background-image:url(&quot;data:image/svg+xml,'
         '%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 width=%27240%27 height=%27240%27%3E%3Cfilter id=%27n%27%3E'
         '%3CfeTurbulence type=%27fractalNoise%27 baseFrequency=%27.9%27 numOctaves=%272%27 stitchTiles=%27stitch%27/%3E'
         '%3C/filter%3E%3Crect width=%27100%25%27 height=%27100%25%27 filter=%27url(%23n)%27/%3E%3C/svg%3E&quot;)"></div>')


def layout(fmt, W, H):
    """Zone principali per formato. Nel 9:16 si lasciano libere le aree coperte dall'interfaccia di Reels/Stories."""
    # auto ridotta di ~7% rispetto alla prima versione; car_y abbassato di metà della riduzione per restare centrata
    if fmt == "9x16":
        return dict(top=250, car_y=620, car_w=0.89, car_max_h=595, bottom_safe=380)
    if fmt == "4x5":
        return dict(top=60, car_y=360, car_w=0.855, car_max_h=595, bottom_safe=60)
    return dict(top=50, car_y=305, car_w=0.71, car_max_h=445, bottom_safe=50)


def car_block(v, car_src, ratio, W, L):
    # larghezza limitata anche dall'altezza massima: le auto "alte" (furgoni, 500) non invadono testi e prezzo
    cw = min(W * L["car_w"], L["car_max_h"] * ratio)
    ch = cw / ratio
    y = L["car_y"]
    left = (W - cw) / 2
    sh_src, geo = v["_shadow"]
    shadow = (f'<img src="{sh_src}" style="position:absolute;z-index:2;left:{left - geo["pad_x"] * cw}px;'
              f'top:{y}px;width:{geo["w"] * cw}px">')
    return (shadow + f'<div class="car" style="top:{y}px;width:{cw}px"><img src="{car_src}"></div>'), y + ch


def is_km0(v):
    return v.get("state", "KM 0") == "KM 0"


def state_badge(v, style, tag="div"):
    """Cartellino rosso KM 0: solo sulle KM0 (sulle usate i km sono già nei dati)."""
    if not is_km0(v):
        return ""
    return f'<{tag} class="badge" style="background:{C["rosso"]};color:#fff;{style}">KM 0</{tag}>'


def chips(v, bg, fg):
    items = [km_txt(v["km"]), v["year"], fuel_label(v), GEAR.get(v["gear"], "")]
    return "".join(f'<span class="chip" style="background:{bg};color:{fg}">{i}</span>' for i in items if i)


def html_studio(v, car_src, ratio, fmt, W, H):
    L = layout(fmt, W, H)
    car, car_bottom = car_block(v, car_src, ratio, W, L)
    badge2 = (f'<div class="badge" style="background:{C["navy"]};color:#fff;font-size:24px;padding:10px 18px;border-radius:8px">Pronta consegna</div>'
              if v["prompt_delivery"] else "")
    return f"""
<div class="c" style="background:radial-gradient(ellipse 85% 55% at 50% {(L['car_y'] + car_bottom) / 2 / H * 100:.0f}%,#ffffff 0%,#f4f7fb 50%,#e6edf4 100%)">
  {GRAIN}
  <div class="logo" style="position:absolute;left:60px;top:{L['top']}px;width:250px">{LOGO}</div>
  <div style="position:absolute;right:60px;top:{L['top'] + 8}px;display:flex;gap:12px;align-items:center">
    {badge2}
    {state_badge(v, 'font-size:34px;padding:10px 22px;border-radius:8px')}
  </div>
  <div style="position:absolute;left:60px;right:60px;top:{L['top'] + 120}px">
    <div class="t" style="font-weight:800;font-size:64px;color:{C['navy']};line-height:1.05">{v['make']} {v['model']}</div>
    <div style="font-size:28px;color:{C['navy']};opacity:.7;margin-top:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{v['trim']}</div>
  </div>
  {car}
  <div style="position:absolute;left:60px;right:60px;bottom:{L['bottom_safe']}px;display:flex;justify-content:space-between;align-items:flex-end">
    <div class="chips" style="max-width:560px">{chips(v, '#ffffff', C['navy'])}</div>
    <div style="text-align:right">
      <div class="t" style="font-weight:900;font-size:84px;color:{C['azzurro']};line-height:1">{euro(v['price'])}</div>
      <div class="foot" style="color:{C['navy']};margin-top:8px">{KIT['footer']}</div>
    </div>
  </div>
</div>"""


def html_premium(v, car_src, ratio, fmt, W, H):
    L = layout(fmt, W, H)
    car, car_bottom = car_block(v, car_src, ratio, W, L)
    return f"""
<div class="c" style="background:radial-gradient(ellipse 70% 45% at 50% {(car_bottom - 120) / H * 100:.0f}%,#0a5ea8 0%,{C['navy']} 60%,#001a35 100%)">
  {GRAIN}
  <div class="logo white" style="position:absolute;left:50%;transform:translateX(-50%);top:{L['top']}px;width:230px">{LOGO}</div>
  <div style="position:absolute;left:60px;right:60px;top:{L['top'] + 120}px;text-align:center;color:#fff">
    <div class="t" style="font-weight:700;font-size:58px;line-height:1.05">{v['make']} <span style="color:{C['azzurro']}">{v['model']}</span></div>
    <div style="font-size:26px;opacity:.75;margin-top:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{v['trim']}</div>
  </div>
  {car}
  <div style="position:absolute;left:60px;right:60px;bottom:{L['bottom_safe']}px;text-align:center;color:#fff">
    <div class="chips" style="justify-content:center;margin-bottom:26px">{chips(v, 'rgba(255,255,255,.12)', '#fff')}</div>
    <div style="display:inline-flex;align-items:center;gap:22px">
      {state_badge(v, 'font-size:28px;padding:8px 18px;border-radius:6px', tag='span')}
      <span class="t" style="font-weight:800;font-size:80px;line-height:1">{euro(v['price'])}</span>
    </div>
    <div class="foot" style="margin-top:14px">{KIT['footer']}</div>
  </div>
</div>"""


def html_promo(v, car_src, ratio, fmt, W, H):
    L = layout(fmt, W, H)
    car, car_bottom = car_block(v, car_src, ratio, W, L)
    sub = "Pronta consegna" if v["prompt_delivery"] else "Disponibile subito"
    return f"""
<div class="c" style="background:radial-gradient(ellipse 80% 55% at 50% {(L['car_y'] + car_bottom) / 2 / H * 100:.0f}%,#3dbaf0 0%,{C['azzurro']} 50%,#0083c0 100%)">
  {GRAIN}
  <div style="position:absolute;left:44px;top:{L['top'] - 12}px;background:#fff;padding:14px 20px;border-radius:14px;box-shadow:0 6px 18px rgba(0,44,88,.18)">
    <div class="logo" style="width:200px">{LOGO}</div>
  </div>
  <div style="position:absolute;right:0;top:{L['top']}px;background:{C['rosso']};color:#fff;padding:18px 40px 18px 34px;border-radius:14px 0 0 14px;text-align:right;box-shadow:0 6px 18px rgba(0,44,88,.25)">
    <div class="badge" style="font-size:44px;line-height:1">{'KM 0' if is_km0(v) else 'Usato'}</div>
    <div style="font-weight:600;font-size:22px;margin-top:4px">{sub}</div>
  </div>
  <div style="position:absolute;left:60px;right:60px;top:{L['top'] + 150}px">
    <div class="t" style="font-weight:900;font-size:72px;color:#fff;line-height:1;text-transform:uppercase;text-shadow:0 2px 14px rgba(0,44,88,.25)">{v['make']} {v['model']}</div>
    <div style="font-size:28px;color:#fff;opacity:.85;margin-top:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{v['trim']}</div>
  </div>
  {car}
  <div style="position:absolute;left:60px;right:60px;bottom:{L['bottom_safe']}px;display:flex;justify-content:space-between;align-items:flex-end">
    <div class="chips" style="max-width:540px">{chips(v, 'rgba(255,255,255,.22)', '#fff')}</div>
    <div style="background:{C['navy']};color:#fff;padding:16px 28px;border-radius:14px;text-align:right;box-shadow:0 8px 24px rgba(0,44,88,.35)">
      <div style="font-size:22px;opacity:.8">Tuo a</div>
      <div class="t" style="font-weight:900;font-size:76px;line-height:1">{euro(v['price'])}</div>
    </div>
  </div>
</div>"""


STYLES = {"studio": html_studio, "premium": html_premium, "promo": html_promo}


def main(model, only=None):
    vehicles = json.load(open(DATA / "vehicles.json", encoding="utf-8"))
    if only:
        vehicles = [v for v in vehicles if v["id"] in only.split(",")]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for v in vehicles:
            src = DATA / v["id"] / "cut" / f"{model}.png"
            if not src.exists():
                print("manca", src)
                continue
            clean = DATA / v["id"] / "cut" / f"{model}.clean.png"
            w, h = clean_cutout(src, clean)
            sh = DATA / v["id"] / "cut" / f"{model}.shadow.png"
            v["_shadow"] = (sh.as_uri(), make_shadow(clean, sh))
            for fmt, (W, H) in KIT["formats"].items():
                page = browser.new_page(viewport={"width": W, "height": H})
                for style, fn in STYLES.items():
                    body = fn(v, clean.as_uri(), w / h, fmt, W, H)
                    doc = f"<html><head><meta charset='utf-8'><style>{CSS.replace('VARW', str(W)).replace('VARH', str(H))}</style></head><body>{body}</body></html>"
                    tmp = OUT / "html" / f"{v['id']}_{style}_{fmt}.html"
                    tmp.parent.mkdir(parents=True, exist_ok=True)
                    tmp.write_text(doc, encoding="utf-8")
                    page.goto(tmp.as_uri())
                    page.evaluate("document.fonts.ready")
                    dst = OUT / v["id"] / f"{style}_{fmt}.jpg"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(dst), type="jpeg", quality=93)
                page.close()
            print("ok", v["id"], v["make"], v["model"])
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "isnet-general-use", sys.argv[2] if len(sys.argv) > 2 else None)
