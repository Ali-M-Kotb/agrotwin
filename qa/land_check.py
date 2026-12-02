"""Does the farmland check (backend/landcheck.py) agree with people's maps?

Independent labels: OpenStreetMap land-use polygons drawn by people (farmland, orchard, residential, industrial, water,
sand/desert), sampled across Egypt's regions. For each polygon we take its most interior point (furthest from the edges)
and run the land check there. OSM is not perfect either (old polygons, coarse outlines), so disagreements are listed for
a human to look at.

    python qa/land_check.py [--per-class 40] [--workers 6]   →  qa/LANDCHECK.md, qa/LANDCHECK.json

What matters most for a farmer who depends on it:
  false farmland   a town, water or desert point called farmland (AgroTwin would give crop advice there)
  false rejection  a real field called not-farmland (the farmer is turned away)
"uncertain" is not counted as right or wrong: the farmer is asked to confirm the pin, and every result is flagged.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import landcheck as lc  # noqa: E402

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
REGIONS = {  # south, west, north, east
    "Nile Delta": (30.3, 29.8, 31.6, 32.3), "Middle Egypt": (27.5, 30.3, 29.8, 31.4), "Upper Egypt": (24.0, 32.0, 27.5, 33.2),
    "West Delta new lands": (30.0, 29.6, 31.0, 30.4), "North coast": (30.8, 25.5, 31.6, 29.5), "Sinai and Canal": (29.8, 32.0, 31.4, 34.0),
}
CLASSES = {
    "farmland": ('way["landuse"="farmland"]', "farmland"),
    "orchard": ('way["landuse"="orchard"]', "farm_or_unsure"),
    "residential": ('way["landuse"="residential"]', "not_farmland"),
    "industrial": ('way["landuse"="industrial"]', "not_farmland"),
    "water": ('way["natural"="water"]', "not_farmland"),
    "sand_desert": ('way["natural"~"^(sand|bare_rock|scree)$"]', "not_farmland"),
}


def overpass(q: str) -> dict:
    last = None
    for url in OVERPASS * 2:
        try:
            r = requests.post(url, data={"data": q}, timeout=200, headers={"User-Agent": "agrotwin-qa/1.0"})
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}"
        except requests.RequestException as exc:
            last = str(exc)
        time.sleep(5)
    raise RuntimeError(f"Overpass failed: {last}")


def _inside(x, y, poly):
    c = False
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-15) + x1:
            c = not c
    return c


def _edge_dist_m(x, y, poly):
    best = 1e18
    k = math.cos(math.radians(y)) * 111_320
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i - 1], poly[i]
        ax, ay, bx, by, px, py = x1 * k, y1 * 111_320, x2 * k, y2 * 111_320, x * k, y * 111_320
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy + 1e-9)))
        best = min(best, math.hypot(px - ax - t * dx, py - ay - t * dy))
    return best


def interior_point(poly, rng):
    """Most interior of 60 random inside points (a cheap pole of inaccessibility)."""
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    best, bd = None, -1
    for _ in range(400):
        x, y = rng.uniform(min(xs), max(xs)), rng.uniform(min(ys), max(ys))
        if _inside(x, y, poly):
            d = _edge_dist_m(x, y, poly)
            if d > bd:
                best, bd = (y, x), d
            if bd > 0 and _ >= 60:
                break
    return best, bd


def sample(per_class: int, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    pts = []
    for cls, (sel, expect) in CLASSES.items():
        cands = []
        for region, (s, w, n, e) in REGIONS.items():
            q = f'[out:json][timeout:180];{sel}({s},{w},{n},{e});out geom 400;'
            try:
                for el in overpass(q).get("elements", []):
                    g = [(p["lon"], p["lat"]) for p in el.get("geometry", [])]
                    if len(g) >= 4:
                        cands.append((region, el["id"], g))
            except RuntimeError as exc:
                print(f"  {cls} {region}: {exc}")
        rng.shuffle(cands)
        got = 0
        for region, wid, g in cands:
            p, d = interior_point(g, rng)
            if p is None or d < 40:            # too thin to test with a 100 m window
                continue
            pts.append(dict(label=cls, expect=expect, region=region, osm_way=wid, lat=round(p[0], 5), lon=round(p[1], 5), edge_m=round(d)))
            got += 1
            if got >= per_class:
                break
        print(f"  {cls}: {got} points from {len(cands)} polygons")
    return pts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=40)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--rescore", action="store_true", help="re-score the points in qa/LANDCHECK.json from cached answers")
    a = ap.parse_args()
    lc.CACHE = ROOT / "data" / "training" / "raw" / "landqa"      # git-ignored; keeps QA points out of the app cache
    lc.CACHE.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if a.rescore:
        prev = json.loads((ROOT / "qa" / "LANDCHECK.json").read_text())["points"]
        pts = [{k: p[k] for k in ("label", "expect", "region", "osm_way", "lat", "lon", "edge_m")} for p in prev]
    else:
        pts = sample(a.per_class)

    def run(p):
        try:
            r = lc.check(p["lat"], p["lon"])
        except Exception as exc:  # noqa: BLE001
            r = dict(verdict="error", reason=str(exc)[:120])
        return dict(p, verdict=r.get("verdict"), confidence=r.get("confidence"), failed=list((r.get("sources_failed") or {})),
                    wc=next((e["centre_name"] for e in r.get("evidence", []) if e["kind"] == "worldcover"), None))
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        res = list(pool.map(run, pts))

    def ok(r):
        if r["expect"] == "farm_or_unsure":
            return r["verdict"] in ("farmland", "uncertain")
        return r["verdict"] == r["expect"]
    scored = [r for r in res if r["verdict"] in ("farmland", "not_farmland", "uncertain")]
    decided = [r for r in scored if r["verdict"] != "uncertain"]
    non_farm = [r for r in scored if r["expect"] == "not_farmland"]
    farm = [r for r in scored if r["expect"] == "farmland"]
    false_farm = [r for r in non_farm if r["verdict"] == "farmland"]
    false_rej = [r for r in farm if r["verdict"] == "not_farmland"]
    summary = dict(
        points=len(res), scored=len(scored), errors=len(res) - len(scored),
        accuracy_decided=round(sum(ok(r) for r in decided) / max(len(decided), 1), 3),
        uncertain_share=round(sum(r["verdict"] == "uncertain" for r in scored) / max(len(scored), 1), 3),
        false_farmland_rate=round(len(false_farm) / max(len(non_farm), 1), 3),
        false_rejection_rate=round(len(false_rej) / max(len(farm), 1), 3),
        farmland_recall=round(sum(r["verdict"] == "farmland" for r in farm) / max(len(farm), 1), 3),
        elapsed_min=round((time.time() - t0) / 60, 1))
    by = {}
    for cls in CLASSES:
        rs = [r for r in scored if r["label"] == cls]
        by[cls] = dict(n=len(rs), **{v: sum(r["verdict"] == v for r in rs) for v in ("farmland", "uncertain", "not_farmland")})
    out = dict(summary=summary, by_class=by, disagreements=[r for r in scored if not ok(r) and r["verdict"] != "uncertain"],
               points=res, labels="OpenStreetMap land-use polygons (ODbL), most interior point of each", generated_by="qa/land_check.py")
    (ROOT / "qa" / "LANDCHECK.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    L = ["# Farmland check vs OpenStreetMap land use", "",
         f"_Computed by `python qa/land_check.py` ({summary['elapsed_min']} min). Labels: OpenStreetMap land-use polygons drawn by "
         "people (independent of the satellites), the most interior point of each, sampled across six regions of Egypt._", "",
         "| measure | value |", "|---|---|",
         f"| points tested | {summary['scored']} (+{summary['errors']} where no source answered) |",
         f"| **false farmland** (town, water or desert called farmland) | **{summary['false_farmland_rate']:.1%}** of {len(non_farm)} |",
         f"| **false rejection** (OSM farmland called not-farmland) | **{summary['false_rejection_rate']:.1%}** of {len(farm)} |",
         f"| farmland recognised as farmland | {summary['farmland_recall']:.1%} |",
         f"| accuracy where the check gave a verdict | {summary['accuracy_decided']:.1%} |",
         f"| asked the farmer to confirm (uncertain) | {summary['uncertain_share']:.1%} |", "",
         "| OSM label | n | farmland | uncertain | not farmland |", "|---|---|---|---|---|"]
    L += [f"| {c} | {v['n']} | {v['farmland']} | {v['uncertain']} | {v['not_farmland']} |" for c, v in by.items()]
    L += ["", "## Disagreements (for a human to look at: OSM can be out of date too)", "",
          "| OSM label | region | lat, lon | check said | 10 m map at the point |", "|---|---|---|---|---|"]
    L += [f"| {r['label']} | {r['region']} | {r['lat']}, {r['lon']} | {r['verdict']} | {r['wc']} |" for r in out["disagreements"]]
    L += ["", "Orchards count as right when called farmland or uncertain: AgroTwin's plans cover field crops, and trees are flagged."]
    (ROOT / "qa" / "LANDCHECK.md").write_text("\n".join(L) + "\n")
    print(json.dumps(summary, indent=1))
    print(json.dumps(by, indent=1))


if __name__ == "__main__":
    main()
