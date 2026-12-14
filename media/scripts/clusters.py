"""Gruppi di auto gemelle e capofila (Fase A).

Uso: python scripts/clusters.py <meta_vehicles.csv> [stato_precedente.json] [--out out/clusters] [--report cluster-report.html]

Regole decise con l'utente (11/12/2026):
  - si raggruppano SOLO le KM0, per marca + modello + allestimento + colore + alimentazione + cambio
  - le usate restano tutte singole (ognuna è capofila di sé stessa)
  - capofila = l'auto col prezzo più basso del gruppo; è "appiccicosa": resta capofila finché è in stock
    e nessuna gemella costa MENO di lei (a parità di prezzo resta lei, così il video non si rifà)
  - a parità di prezzo tra nuove candidate: meno km, poi da più tempo in stock, poi vehicle_id
  - il segnale va in custom_label_1: "capofila" / "gemella" (prima conteneva la fascia di prezzo)

Uscite:
  clusters.json  {vehicle_id: {"group": id_gruppo, "role": "capofila"|"gemella", "size": n, "lead": id_capofila}}
                 è anche lo stato da passare la notte dopo, per la stabilità delle capofila
  changes.json   capofila nuove/cambiate rispetto allo stato precedente (servono al render dei video)
"""
import csv
import hashlib
import html
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

KEY_FIELDS = ["make", "model", "trim", "exterior_color", "fuel_type", "transmission"]
KM0 = "KM 0"


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def price_of(r):
    try:
        return float((r.get("price") or "").split()[0])
    except (ValueError, IndexError):
        return float("inf")


def km_of(r):
    try:
        return float(r.get("mileage.value") or 0)
    except ValueError:
        return 0.0


def group_id(r):
    if r.get("custom_label_0") != KM0:
        return f"u-{r['vehicle_id']}"
    key = "|".join(norm(r.get(f)) for f in KEY_FIELDS)
    return "k-" + hashlib.sha1(key.encode()).hexdigest()[:10]


def build(rows, prev=None):
    prev = prev or {}
    groups = defaultdict(list)
    for r in rows:
        groups[group_id(r)].append(r)

    out, changes = {}, []
    for gid, cars in groups.items():
        best = min(price_of(c) for c in cars)
        ids = {c["vehicle_id"] for c in cars}
        # capofila precedente del gruppo, se ancora in stock e non battuta sul prezzo
        old_leads = [vid for vid in ids if prev.get(vid, {}).get("role") == "capofila"]
        keep = [vid for vid in old_leads
                if price_of(next(c for c in cars if c["vehicle_id"] == vid)) <= best]
        if keep:
            lead = sorted(keep)[0]
        else:
            lead = min(cars, key=lambda c: (price_of(c), km_of(c), c.get("date_first_on_lot") or "9999",
                                            c["vehicle_id"]))["vehicle_id"]
        for c in cars:
            vid = c["vehicle_id"]
            out[vid] = {"group": gid, "role": "capofila" if vid == lead else "gemella",
                        "size": len(cars), "lead": lead}
        if prev and prev.get(lead, {}).get("role") != "capofila":
            reason = "nuova auto" if lead not in prev else "cambio capofila"
            changes.append({"vehicle_id": lead, "group": gid, "reason": reason})
    return out, changes


def report(rows, res, path):
    by_id = {r["vehicle_id"]: r for r in rows}
    groups = defaultdict(list)
    for vid, g in res.items():
        groups[g["group"]].append(vid)
    km0 = sorted((g for g in groups if g.startswith("k-")), key=lambda g: -len(groups[g]))
    n_km0 = sum(len(groups[g]) for g in km0)
    n_used = sum(1 for g in groups if g.startswith("u-"))
    leads = sum(1 for v in res.values() if v["role"] == "capofila")

    def eur(x):
        return f"{x:,.0f} €".replace(",", ".")

    cards = []
    for g in km0:
        ids = sorted(groups[g], key=lambda v: (res[v]["role"] != "capofila", price_of(by_id[v])))
        lead = by_id[ids[0]]
        prices = [price_of(by_id[v]) for v in ids]
        img = lead.get("image[0].url", "")
        others = "".join(
            f'<li>{html.escape(v)} · {eur(price_of(by_id[v]))} · {html.escape(by_id[v].get("custom_label_4", ""))}</li>'
            for v in ids[1:])
        spread = eur(min(prices)) if min(prices) == max(prices) else f"{eur(min(prices))} – {eur(max(prices))}"
        cards.append(f"""
<div class="card"><img src="{html.escape(img)}" loading="lazy">
 <div class="b"><div class="n">{len(ids)}×</div>
  <h3>{html.escape(lead['make'])} {html.escape(lead['model'])}</h3>
  <p class="t">{html.escape(lead['trim'])} · {html.escape(lead['exterior_color'])} · {html.escape(lead['fuel_type'])} · {html.escape(lead['transmission'])}</p>
  <p><b>Capofila {html.escape(lead['vehicle_id'])}</b> · {eur(price_of(lead))} · {html.escape(lead.get('custom_label_4', ''))}
     · <a href="{html.escape(lead['url'])}" target="_blank">scheda</a></p>
  <p class="t">Prezzi nel gruppo: {spread}</p>
  {'<details><summary>Gemelle</summary><ul>' + others + '</ul></details>' if others else ''}
 </div></div>""")

    Path(path).write_text(f"""<!doctype html><html lang="it"><head><meta charset="utf-8">
<title>Gruppi KM0 e capofila</title><style>
body{{font-family:Inter,system-ui,sans-serif;background:#f4f7fb;color:#002c58;margin:0;padding:28px}}
h1{{margin:0 0 6px}} .sum{{display:flex;gap:14px;margin:18px 0 24px;flex-wrap:wrap}}
.k{{background:#fff;border-radius:12px;padding:14px 18px;box-shadow:0 1px 3px #0001}} .k b{{font-size:26px;display:block}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:16px}}
.card{{background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 1px 3px #0001}}
.card img{{width:100%;aspect-ratio:4/3;object-fit:cover;background:#dde6f0}}
.b{{padding:12px 16px;position:relative}} .n{{position:absolute;right:14px;top:10px;background:#009fe3;color:#fff;
border-radius:8px;padding:2px 10px;font-weight:800}} h3{{margin:0 60px 4px 0;font-size:17px}}
p{{margin:4px 0;font-size:13.5px}} .t{{color:#5a6f86}} a{{color:#009fe3}} ul{{font-size:12.5px;padding-left:18px;color:#5a6f86}}
</style></head><body>
<h1>Gruppi KM0 e capofila</h1>
<div class="t">Gemelle = stessa marca, modello, allestimento, colore, alimentazione e cambio. Capofila = prezzo più basso.</div>
<div class="sum">
 <div class="k"><b>{len(rows)}</b>auto nel feed</div>
 <div class="k"><b>{n_km0}</b>KM0 in {len(km0)} gruppi</div>
 <div class="k"><b>{n_used}</b>usate (tutte singole)</div>
 <div class="k"><b>{leads}</b>capofila = video</div>
 <div class="k"><b>{len(rows) - leads}</b>gemelle (solo immagini)</div>
</div>
<div class="grid">{''.join(cards)}</div></body></html>""", encoding="utf-8")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("feed")
    ap.add_argument("prev", nargs="?")
    ap.add_argument("--out", default="out/clusters")
    ap.add_argument("--report")
    a = ap.parse_args(argv)
    rows = list(csv.DictReader(open(a.feed, encoding="utf-8")))
    prev = json.load(open(a.prev, encoding="utf-8")) if a.prev and Path(a.prev).exists() else {}
    res, changes = build(rows, prev)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    json.dump(res, open(out_dir / "clusters.json", "w", encoding="utf-8"), indent=0)
    json.dump(changes, open(out_dir / "changes.json", "w", encoding="utf-8"), indent=1)
    if a.report:
        report(rows, res, a.report)
    leads = sum(1 for v in res.values() if v["role"] == "capofila")
    print(f"{len(rows)} auto · {leads} capofila · {len(rows) - leads} gemelle · {len(changes)} capofila nuove/cambiate")


if __name__ == "__main__":
    main(sys.argv[1:])
