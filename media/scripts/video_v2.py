"""Video v2 (8 s): una sola scena, SOLO foto scontornate, scie luminose di brand.

Uso: python scripts/video_v2.py <vehicle_id> <9x16|4x5> <premium|promo|studio> [prezzo_feed_csv]

Concetto (ispirato al formato "una scena" dei video catalogo):
  - sfondo omogeneo del brand, sempre lo stesso per tutto il video: niente foto reali con lo showroom
  - 3 angolazioni della stessa auto, tutte scontornate con la stessa ombra → aspetto uniforme
  - scie luminose nei colori del logo, solo dietro l'auto e lontane dai testi; una scia "cometa" accompagna i cambi
  - testi che entrano con una barra a tendina: marca/modello, prezzo, dati; alla fine l'invito all'azione
Angolazioni scelte da scripts/angles.py (data_v2/<id>/angles.json).
"""
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
from render import C, GEAR, GRAIN, KIT, LOGO, ROOT, euro, fuel_label, km_txt  # noqa: E402
from shadow import make_shadow  # noqa: E402

T, FPS, CRF = 8.0, 30, 22
DATA, DATA2, OUT = ROOT / "data", ROOT / "data_v2", ROOT / "out" / "video_v2"

THEMES = {
    # sfondo, testo, accento, scie (nucleo, alone), logo
    "premium": dict(bg=f"radial-gradient(ellipse 90% 60% at 50% 48%,#0b4f8f 0%,{C['navy']} 55%,#001326 100%)",
                    ink="#ffffff", accent=C["azzurro"], core="#ffffff", glow=C["azzurro"], logo="white",
                    bar=C["azzurro"], sub="rgba(255,255,255,.9)"),
    "promo": dict(bg="radial-gradient(ellipse 90% 60% at 50% 48%,#45bff2 0%,#009fe3 50%,#0078b4 100%)",
                  ink="#ffffff", accent=C["navy"], core="#ffffff", glow="#bfeaff", logo="plate",
                  bar=C["navy"], sub="rgba(255,255,255,.85)"),
    "studio": dict(bg="radial-gradient(ellipse 90% 60% at 50% 48%,#ffffff 0%,#f1f5fa 55%,#dde6f0 100%)",
                   ink=C["navy"], accent=C["azzurro"], core=C["azzurro"], glow="#7fd0f5", logo="",
                   bar=C["azzurro"], sub="rgba(0,44,88,.7)"),
}
EASE = "animation-timing-function:cubic-bezier(.22,.8,.24,1)"
LIN = "animation-timing-function:linear"
_kf = []


def anim(points, ease=EASE):
    """points = [(secondi, 'css'), ...] → animazione CSS lunga T, pilotata fotogramma per fotogramma."""
    name = f"k{len(_kf)}"
    points = [(0.0, points[0][1])] + list(points) + [(T, points[-1][1])]
    steps = " ".join(f"{min(max(t, 0), T) / T * 100:.3f}%{{{css};{ease}}}" for t, css in points)
    _kf.append(f"@keyframes {name}{{{steps}}}")
    return f"animation:{name} {T}s linear 0s both paused;"


def wave(W, y0, amp, wl, phase, tilt=0.0, x0=-250, x1=None, step=18):
    x1 = W + 250 if x1 is None else x1
    pts = [(x, y0 + amp * math.sin(2 * math.pi * x / wl + phase) + tilt * x) for x in range(x0, x1 + step, step)]
    return "M" + " L".join(f"{x:.0f},{y:.1f}" for x, y in pts)


def glow_paths(th, w, path):
    """Alone disegnato: due tratti più larghi e trasparenti nel colore dell'alone sotto il tratto principale.
    Sostituisce filter:drop-shadow, che in Chromium headless rendeva ogni fotogramma ~5 volte più lento."""
    return (f'<g stroke="{th["glow"]}" opacity=".10">{path(w * 6)}</g>'
            f'<g stroke="{th["glow"]}" opacity=".22">{path(w * 3)}</g>'
            f'<g stroke="{th["glow"]}" opacity=".45">{path(w * 1.7)}</g>'
            f'<g stroke="{th["core"]}">{path(w)}</g>')


def ribbons(W, H, th, lines, layer_id):
    """lines = [(path_d, width, opacity, t_draw, drift_px)]: si disegnano e poi scorrono lentamente."""
    out = []
    for d, w, op, t0, drift in lines:
        draw = anim([(t0, "stroke-dashoffset:1"), (t0 + 1.1, "stroke-dashoffset:0")])
        move = anim([(0, "transform:translateX(0)"), (T, f"transform:translateX({drift}px)")], ease=LIN)
        out.append(f'<g style="{move}">' + glow_paths(th, w, lambda sw: (
            f'<path d="{d}" pathLength="1" stroke-dasharray="1 1" style="stroke-width:{sw};opacity:{op};{draw}"/>'))
            + '</g>')
    return f"""<svg class="rib" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <g fill="none" stroke-linecap="round">{''.join(out)}</g></svg>"""


def comets(W, H, th, paths):
    """Scie veloci (un tratto luminoso che corre lungo la curva): coprono i cambi di angolazione."""
    out = []
    for d, w, t0 in paths:
        run = anim([(t0, "stroke-dashoffset:0.35;opacity:1"), (t0 + 0.75, "stroke-dashoffset:-1;opacity:1"),
                    (t0 + 0.8, "stroke-dashoffset:-1;opacity:0")], ease="animation-timing-function:cubic-bezier(.5,0,.3,1)")
        out.append(glow_paths(th, w, lambda sw: (
            f'<path d="{d}" pathLength="1" stroke-dasharray="0.35 1" style="stroke-width:{sw};{run}"/>')))
    return f"""<svg class="rib" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <g fill="none" stroke-linecap="round">{''.join(out)}</g></svg>"""


def reveal(t0, text_html, style, th, t_out=None):
    """Testo che entra con una barra a tendina (ed eventualmente esce allo stesso modo)."""
    bar_pts = [(t0, "transform:translateX(-101%)"), (t0 + 0.28, "transform:translateX(0)"),
               (t0 + 0.34, "transform:translateX(0)"), (t0 + 0.62, "transform:translateX(101%)")]
    txt_pts = [(t0 + 0.30, "opacity:0"), (t0 + 0.31, "opacity:1")]
    if t_out:
        # la barra resta fuori a destra e "salta" a sinistra tra due fotogrammi (senza ripassare sul testo)
        bar_pts += [(t_out - 0.01, "transform:translateX(101%)"), (t_out - 0.005, "transform:translateX(-101%)"),
                    (t_out, "transform:translateX(-101%)"), (t_out + 0.28, "transform:translateX(0)"),
                    (t_out + 0.34, "transform:translateX(0)"), (t_out + 0.62, "transform:translateX(101%)")]
        txt_pts += [(t_out + 0.30, "opacity:1"), (t_out + 0.31, "opacity:0")]
    bar, txt = anim(bar_pts, ease=LIN), anim(txt_pts, ease=LIN)
    return f"""<div class="rv" style="{style}"><div style="{txt}">{text_html}</div>
  <div class="bar" style="background:{th['bar']};{bar}"></div></div>"""


def tight_cut(cut):
    """Ritaglia lo scontorno sull'auto vera: via i margini trasparenti e i piccoli residui staccati.
    Così ogni angolazione ha lo stesso riferimento (bordi dell'auto) per dimensione e centratura."""
    import numpy as np
    from scipy import ndimage
    dst = cut.with_suffix(".tight.png")
    im = Image.open(cut).convert("RGBA")
    a = np.array(im)[:, :, 3]
    lab, n = ndimage.label(a > 128)
    if n:
        sizes = ndimage.sum(np.ones_like(a), lab, range(1, n + 1))
        keep = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s >= sizes.max() * 0.03])
        keep = ndimage.binary_dilation(keep, iterations=3)
        arr = np.array(im)
        arr[:, :, 3] = np.where(keep, arr[:, :, 3], 0)
        ys, xs = np.where(arr[:, :, 3] > 40)
        im = Image.fromarray(arr).crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    im.save(dst)
    return dst


def live_values(vid, feed_csv):
    if not feed_csv or not Path(feed_csv).exists():
        return {}
    for r in csv.DictReader(open(feed_csv, encoding="utf-8")):
        if r["vehicle_id"] == vid:
            return {"price": r["price"], "km": r["mileage.value"]}
    return {}


def build_html(v, fmt, theme):
    _kf.clear()
    W, H = KIT["formats"][fmt]
    th = THEMES[theme]
    vert = fmt == "9x16"
    pick = json.load(open(DATA2 / v["id"] / "angles.json"))["pick"]

    # --- geometria -----------------------------------------------------------------------------
    top = 250 if vert else 64                  # nel 9:16 la fascia alta resta libera per Reels/Stories
    ground = 1225 if vert else 805              # linea di terra comune a tutte le angolazioni
    max_w, max_h = (W * 0.84, 600) if vert else (W * 0.76, 430)
    price_y = 1300 if vert else 885

    # stessa altezza per tutte le angolazioni (l'altezza dell'auto non cambia girandole attorno),
    # ridotta in modo uniforme se la più larga non ci sta: dimensione costante, sempre centrata
    cuts = [tight_cut(DATA2 / v["id"] / "cut" / f"{idx:02d}.png") for idx in pick]
    ratios = [Image.open(c).size[0] / Image.open(c).size[1] for c in cuts]
    car_h = min(max_h, min(max_w / r for r in ratios))
    cars = []
    for cut, ratio in zip(cuts, ratios):
        h, w = car_h, car_h * ratio
        sh = cut.with_suffix(".shadow.png")
        geo = make_shadow(cut, sh)
        cars.append(dict(src=cut.as_uri(), sh=sh.as_uri(), w=w, h=h, geo=geo))

    # --- tempi: 3 inquadrature, stesso punto e stessa scala; cambi coperti da una scia -------
    s1, s2 = 2.6, 4.9           # cambi di angolazione
    X = "transform:scale"
    shots = [
        anim([(0.05, f"opacity:0;{X}(.94)"), (0.95, f"opacity:1;{X}(1)"),
              (s1, f"opacity:1;{X}(1.03)"), (s1 + 0.3, f"opacity:0;{X}(1.04)")]),
        anim([(s1, f"opacity:0;{X}(.97)"), (s1 + 0.3, f"opacity:1;{X}(1)"),
              (s2, f"opacity:1;{X}(1.03)"), (s2 + 0.3, f"opacity:0;{X}(1.04)")]),
        anim([(s2, f"opacity:0;{X}(.97)"), (s2 + 0.3, f"opacity:1;{X}(1)"),
              (T, f"opacity:1;{X}(1.04)")]),
    ]
    car_layers = []
    for c, a in zip(cars, shots):
        left = (W - c["w"]) / 2
        tp = ground - c["h"]
        sh_left = -c["geo"]["pad_x"] * c["w"]
        car_layers.append(f"""
<div style="position:absolute;left:{left:.0f}px;top:{tp:.0f}px;width:{c['w']:.0f}px;height:{c['h']:.0f}px;
  transform-origin:50% 100%;{a}">
  <img src="{c['sh']}" style="position:absolute;left:{sh_left:.0f}px;top:0;width:{c['geo']['w'] * c['w']:.0f}px">
  <img src="{c['src']}" style="position:absolute;left:0;top:0;width:100%">
</div>""")

    # --- scie ----------------------------------------------------------------------------------
    # tutte le scie stanno DIETRO l'auto, nella fascia dell'auto: sopra c'è il titolo, sotto prezzo e dati
    gy = ground
    back = [  # (y di partenza, ampiezza, lunghezza d'onda, fase, pendenza) → fascio che sale verso destra
        (wave(W, gy - 50, 45, 900, 0.3, -0.10), 5, .95, 0.20, -90),
        (wave(W, gy - 120, 60, 1100, 1.4, -0.12), 6, .8, 0.32, -120),
        (wave(W, gy - 210, 70, 1300, 4.0, -0.13), 4, .6, 0.56, -140),
        (wave(W, gy - 300, 55, 950, 5.1, -0.09), 3, .55, 0.68, -100),
        (wave(W, gy - 400, 50, 1200, 2.2, -0.07), 2.5, .45, 0.9, -60),
        (wave(W, gy - 480, 40, 1000, 0.8, -0.05), 2, .4, 1.0, -50),
    ]
    comet = [
        (wave(W, gy - 180, 110, 1100, 0.6, -0.20), 9, s1 - 0.25),
        (wave(W, gy - 60, 80, 1000, 2.7, -0.14), 7, s1 - 0.15),
        (wave(W, gy - 260, 120, 1200, 4.2, -0.22), 9, s2 - 0.25),
        (wave(W, gy - 90, 90, 900, 1.1, -0.12), 7, s2 - 0.15),
    ]
    # maschera verticale: le scie svaniscono prima di arrivare al titolo e prima della zona prezzo
    m_top, m_bot = (600, 1270) if vert else (340, 850)
    mask = (f"linear-gradient(to bottom,transparent {m_top}px,#000 {m_top + 110}px,"
            f"#000 {m_bot - 60}px,transparent {m_bot}px)")
    back_svg = ribbons(W, H, th, back, "b")
    comet_svg = comets(W, H, th, comet)

    # --- testi ---------------------------------------------------------------------------------
    t_cta = 5.7
    fs_title = 76 if vert else 60
    title_html = (f'<div class="t" style="font-weight:800;font-size:{fs_title}px;line-height:1.02">{v["make"]}<br>'
                  f'<span style="color:{th["accent"]}">{v["model"]}</span></div>')
    cta_html = (f'<div class="t" style="font-weight:800;font-size:{fs_title}px;line-height:1.02">Prenota la tua<br>'
                f'<span style="color:{th["accent"]}">prova su strada</span></div>')
    title_top = top + (150 if vert else 110)
    title = reveal(0.75, title_html, f"left:64px;top:{title_top}px", th, t_out=t_cta)
    cta = reveal(t_cta + 0.31, cta_html, f"left:64px;top:{title_top}px", th)

    is_km0 = v.get("state", "KM 0") == "KM 0"
    price_html = f'<div class="t" style="font-weight:900;font-size:{104 if vert else 84}px;line-height:1">{euro(v["price"])}</div>'
    price = reveal(1.15, price_html, f"left:64px;top:{price_y}px", th)
    specs = " · ".join(x for x in [km_txt(v["km"]), v["year"], fuel_label(v), GEAR.get(v["gear"], "")] if x)
    specs_html = f'<div style="font-weight:600;font-size:{36 if vert else 30}px;color:{th["ink"]}">{specs}</div>'
    specs_el = reveal(1.45, specs_html, f"left:64px;top:{price_y + (122 if vert else 100)}px", th)
    tag = anim([(1.5, "opacity:0;transform:scale(.5) rotate(-6deg)"), (1.8, "opacity:1;transform:scale(1) rotate(-4deg)")])
    tag_html = (f'<div class="t" style="position:absolute;right:64px;top:{price_y + 6}px;background:{C["rosso"]};color:#fff;'
                f'font-weight:900;font-size:{40 if vert else 34}px;padding:8px 22px;border-radius:10px;{tag}">KM 0</div>') if is_km0 else ""
    site = anim([(t_cta + 0.6, "opacity:0;transform:translateY(16px)"), (t_cta + 1.0, "opacity:1;transform:translateY(0)")])
    site_html = (f'<div style="position:absolute;left:64px;top:{title_top + (175 if vert else 140)}px;font-weight:600;'
                 f'font-size:{32 if vert else 28}px;color:{th["sub"]};{site}">azzurrastore.it · Cuneo · Moncalieri</div>')
    logo_in = anim([(0.0, "opacity:0;transform:translateY(-12px)"), (0.45, "opacity:1;transform:translateY(0)")])
    logo_cls = "white" if th["logo"] == "white" else ""
    plate = "background:#fff;padding:14px 20px;border-radius:12px;" if th["logo"] == "plate" else ""
    fade_in = anim([(0, "opacity:1"), (0.3, "opacity:0")], ease=LIN)

    css = f"""
@import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@600;800;900&family=Inter:wght@500;600&display=block');
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:{W}px;height:{H}px;overflow:hidden;font-family:Inter,sans-serif;color:{th['ink']}}}
.stage{{position:relative;width:{W}px;height:{H}px;overflow:hidden;background:{th['bg']}}}
.rib{{position:absolute;left:0;top:0;overflow:visible;-webkit-mask-image:{mask};mask-image:{mask}}}
.t{{font-family:Montserrat,sans-serif}}
.rv{{position:absolute;overflow:hidden;padding:4px 10px 6px 0}}
.bar{{position:absolute;inset:0}}
.logo svg{{width:100%;height:auto;display:block}}
.logo.white .cls-2,.logo.white path[style*="#002c58"]{{fill:#fff!important}}
{' '.join(_kf)}
"""
    body = f"""
<div class="stage">
  {GRAIN}
  {back_svg}
  {comet_svg}
  {''.join(car_layers)}
  <div class="logo {logo_cls}" style="position:absolute;left:64px;top:{top}px;width:{250 if vert else 210}px;{plate}{logo_in}">{LOGO}</div>
  {title}{cta}{site_html}
  {price}{specs_el}{tag_html}
  <div style="position:absolute;inset:0;background:{C['navy'] if theme != 'studio' else '#fff'};{fade_in}"></div>
</div>"""
    return f"<html><head><meta charset='utf-8'><style>{css}</style></head><body>{body}</body></html>", W, H


def encode(html, W, H, dst, browser):
    """Cattura il documento animato fotogramma per fotogramma e lo monta in MP4 (browser Playwright già aperto)."""
    dst = Path(dst)
    tmp = dst.with_suffix(".html")
    tmp.write_text(html, encoding="utf-8")
    ff = subprocess.Popen([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
                           "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                           "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p",
                           "-c:v", "libx264", "-preset", "medium", "-crf", str(CRF), "-pix_fmt", "yuv420p",
                           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                           "-movflags", "+faststart", str(dst)], stdin=subprocess.PIPE)
    page = browser.new_page(viewport={"width": W, "height": H})
    try:
        page.goto(tmp.as_uri())
        page.evaluate("document.fonts.ready")
        page.wait_for_load_state("networkidle")
        for i in range(int(T * FPS)):
            page.evaluate(f"document.getAnimations().forEach(a=>{{a.currentTime={i * 1000 / FPS}}})")
            ff.stdin.write(page.screenshot(type="jpeg", quality=92))
    finally:
        page.close()
        ff.stdin.close()
        ff.wait()
        tmp.unlink(missing_ok=True)
    if ff.returncode != 0:
        raise RuntimeError(f"ffmpeg ha restituito {ff.returncode}")
    return dst


def render(vid, fmt, theme, feed_csv=None):
    v = next(x for x in json.load(open(DATA / "vehicles.json", encoding="utf-8")) if x["id"] == vid)
    v.update(live_values(vid, feed_csv))   # prezzo e km aggiornati dal feed di oggi
    html, W, H = build_html(v, fmt, theme)
    OUT.mkdir(parents=True, exist_ok=True)
    dst = OUT / f"{vid}_{theme}_{fmt}.mp4"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        encode(html, W, H, dst, browser)
        browser.close()
    print("ok", dst.name, f"{dst.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    render(*sys.argv[1:5])
