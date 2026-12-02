"""Is this point actually farmland? Three independent satellite records, each with its own source tag.

1. ESA WorldCover 2021 (10 m, Sentinel-1/2): the land-cover class at the point and its share in a ~100 m window.
   Read straight from ESA's public cloud-optimised GeoTIFFs: one range request for the file's index, one for the
   1024 x 1024 block holding the point (a few kB). No login, no GDAL.
2. NASA MODIS MCD12Q1 (500 m, yearly since 2001, IGBP classes) via the ORNL DAAC: what the pixel has been in recent years.
3. NASA MODIS MOD13Q1 NDVI (250 m, 16-day): does the point green up and dry down like a crop, season after season?
   This is what catches newly reclaimed desert farms that a 2021 map still calls bare land.

Verdict
    farmland        the map says cropland, or the greenness record shows repeated crop seasons, and the point is not
                    inside a town, a road or water
    not_farmland    built-up, water, or bare land that has never greened in the satellite record; no crop advice is given
    uncertain       mixed signals (orchard or tree cover, grassland, field edge next to a village): the farmer is asked to
                    confirm, and every result says the land check was not conclusive
Every reason shown to the farmer is a measured number with its source. Thresholds live in ASSUMPTIONS below
(tagged assumption:land_*) and are tested by qa/land_check.py against independent OpenStreetMap land-use labels.
"""
from __future__ import annotations

import json
import math
import struct
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import requests

from paths import DATA

CACHE = DATA / "cache"
UA = {"User-Agent": "agrotwin-landcheck/1.0 (NASA Space Apps prototype)"}
WC_URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
ORNL = "https://modis.ornl.gov/rst/api/v1"
VERSION = 5   # bump when the rules change, so cached verdicts are recomputed

WC_CLASSES = {10: "tree cover", 20: "shrubland", 30: "grassland", 40: "cropland", 50: "built-up", 60: "bare / sparse vegetation",
              70: "snow and ice", 80: "water", 90: "herbaceous wetland", 95: "mangroves", 100: "moss and lichen"}
WC_AR = {10: "أشجار", 20: "شجيرات", 30: "حشائش", 40: "أرض زراعية", 50: "مباني", 60: "أرض جرداء / صحراء", 70: "ثلج", 80: "مية",
         90: "أرض رطبة", 95: "مانجروف", 100: "طحالب"}
IGBP = {1: "evergreen needleleaf forest", 2: "evergreen broadleaf forest", 3: "deciduous needleleaf forest", 4: "deciduous broadleaf forest",
        5: "mixed forest", 6: "closed shrubland", 7: "open shrubland", 8: "woody savanna", 9: "savanna", 10: "grassland",
        11: "permanent wetland", 12: "cropland", 13: "urban / built-up", 14: "cropland / natural mosaic", 15: "snow and ice",
        16: "barren", 17: "water"}

ASSUMPTIONS = {
    "land_window_m": (50, "half-width of the ESA WorldCover window around the point (10 m pixels)"),
    "land_crop_share": (0.40, "cropland share in the window that counts as farmland when the greenness record agrees"),
    "land_crop_strong": (0.80, "cropland share in the window that makes the point farmland on the 10 m map alone (unless it never greened)"),
    "land_block_share": (0.50, "built-up or water share in the window that rules the point out"),
    "land_green_peak": (0.40, "NDVI peak a season needs to count as a crop season"),
    "land_green_amp": (0.15, "NDVI rise from the season's low to its peak for a crop season"),
    "land_green_years": (2, "crop seasons in the last 3 agricultural years that make the point farmland on greenness alone"),
    "land_never_green": (0.20, "NDVI that bare land never reaches; below it in every image = never cropped"),
    "land_evergreen": (0.25, "NDVI every season stays at or above this without crop-like swings = trees (an irrigated orchard), not desert"),
}
A = {k: v[0] for k, v in ASSUMPTIONS.items()}

_meta: dict = {}
_meta_lock = threading.Lock()


# ---------------------------------------------------------------------------
# ESA WorldCover: a minimal cloud-optimised GeoTIFF reader (uint8, deflate, tiled; the format ESA publishes)
# ---------------------------------------------------------------------------

def _tile_name(lat: float, lon: float) -> tuple[str, int, int]:
    la, lo = int(math.floor(lat / 3) * 3), int(math.floor(lon / 3) * 3)
    return f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}", la, lo


def _get_range(url: str, start: int, length: int) -> bytes:
    last = None
    for i in range(3):
        try:
            r = requests.get(url, headers={**UA, "Range": f"bytes={start}-{start + length - 1}"}, timeout=40)
            if r.status_code in (200, 206):
                return r.content
            if r.status_code == 404:
                raise FileNotFoundError(url)
            last = RuntimeError(f"HTTP {r.status_code}")
        except requests.RequestException as exc:
            last = exc
        time.sleep(1 + i)
    raise RuntimeError(f"WorldCover read failed: {last}")


def _cog_meta(url: str) -> dict:
    with _meta_lock:
        if url in _meta:
            return _meta[url]
    head = _get_range(url, 0, 65536)
    bo = "<" if head[:2] == b"II" else ">"
    off = struct.unpack(bo + "I", head[4:8])[0]
    n = struct.unpack(bo + "H", head[off:off + 2])[0]
    tags = {}
    for i in range(n):
        e = head[off + 2 + 12 * i: off + 14 + 12 * i]
        tag, typ, cnt = struct.unpack(bo + "HHI", e[:8])
        tags[tag] = (typ, cnt, e[8:12])

    def scalar(tag):
        typ, _, raw = tags[tag]
        return struct.unpack(bo + ("H" if typ == 3 else "I"), raw[:2 if typ == 3 else 4])[0]

    def array(tag):
        typ, cnt, raw = tags[tag]
        size = {3: 2, 4: 4, 16: 8}[typ]
        fmt = {3: "H", 4: "I", 16: "Q"}[typ]
        if size * cnt <= 4:
            return list(struct.unpack(bo + fmt * cnt, raw[:size * cnt]))
        p = struct.unpack(bo + "I", raw)[0]
        buf = head[p:p + size * cnt] if p + size * cnt <= len(head) else _get_range(url, p, size * cnt)
        return list(struct.unpack(bo + fmt * cnt, buf))

    if scalar(259) != 8 or tags.get(317) and scalar(317) != 1:
        raise RuntimeError("unexpected WorldCover compression")
    m = dict(w=scalar(256), h=scalar(257), tw=scalar(322), th=scalar(323), offsets=array(324), counts=array(325))
    with _meta_lock:
        _meta[url] = m
    return m


def worldcover(lat: float, lon: float, half_m: float | None = None) -> dict:
    """Class at the point and class shares in a square window (half-width half_m metres)."""
    half_m = A["land_window_m"] if half_m is None else half_m
    name, la, lo = _tile_name(lat, lon)
    url = WC_URL.format(tile=name)
    m = _cog_meta(url)
    res = 3.0 / m["w"]                                     # degrees per pixel (1/12000 = ~9.3 m)
    col = int((lon - lo) / res)
    row = int((la + 3 - lat) / res)
    rad = max(1, int(round(half_m / (res * 111_320))))
    ntx = math.ceil(m["w"] / m["tw"])
    vals = {}
    blocks = {}
    for r in range(max(0, row - rad), min(m["h"], row + rad + 1)):
        for c in range(max(0, col - rad), min(m["w"], col + rad + 1)):
            ti = (r // m["th"]) * ntx + c // m["tw"]
            if ti not in blocks:
                raw = _get_range(url, m["offsets"][ti], m["counts"][ti])
                blocks[ti] = np.frombuffer(zlib.decompress(raw), np.uint8).reshape(m["th"], m["tw"])
            vals[(r, c)] = int(blocks[ti][r % m["th"], c % m["tw"]])
    centre = vals[(row, col)]
    arr = np.array(list(vals.values()))
    shares = {int(k): round(float((arr == k).mean()), 3) for k in np.unique(arr)}
    return dict(centre=centre, centre_name=WC_CLASSES.get(centre, str(centre)), shares=shares,
                window_m=round(2 * rad * res * 111_320), source="quoted:ESA WorldCover 2021 v200, 10 m (Zanaga et al. 2022)")


# ---------------------------------------------------------------------------
# NASA MODIS: land-cover history (MCD12Q1) and greenness seasons (MOD13Q1)
# ---------------------------------------------------------------------------

def _ornl(product: str, band: str, lat: float, lon: float, dates: list[str]) -> dict:
    r = requests.get(f"{ORNL}/{product}/subset", headers=UA, timeout=60, params=dict(
        latitude=lat, longitude=lon, band=band, startDate=dates[0], endDate=dates[-1], kmAboveBelow=0, kmLeftRight=0))
    r.raise_for_status()
    return {row["calendar_date"]: row["data"][0] for row in r.json().get("subset", [])}


def modis_landcover(lat: float, lon: float) -> dict:
    y = date.today().year
    got = _ornl("MCD12Q1", "LC_Type1", lat, lon, [f"A{y - 8}001", f"A{y}001"])
    years = {int(k[:4]): int(v) for k, v in sorted(got.items())}
    if not years:
        raise RuntimeError("no MCD12Q1 data")
    last = list(years.items())[-3:]
    classes = [c for _, c in last]
    major = max(set(classes), key=classes.count)
    return dict(by_year=years, recent=major, recent_name=IGBP.get(major, str(major)),
                source="nasa:MODIS MCD12Q1 v061 LC_Type1 (IGBP), 500 m, via ORNL DAAC")


def ndvi_recent(lat: float, lon: float, cached=None) -> dict:
    """Last ~3 agricultural years of MOD13Q1 NDVI: per year peak, low and whether it looks like a crop season."""
    import pandas as pd
    if cached is not None and len(cached.dropna()) >= 60:
        s = cached.dropna()
    else:
        dates = requests.get(f"{ORNL}/MOD13Q1/dates", headers=UA, timeout=60, params=dict(latitude=lat, longitude=lon)).json()["dates"]
        cut = str(date(date.today().year - 3, 9, 1))
        todo = [d["modis_date"] for d in dates if d["calendar_date"] >= cut]
        chunks = [todo[i:i + 10] for i in range(0, len(todo), 10)]
        pts = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            for got in pool.map(lambda ch: _ornl("MOD13Q1", "250m_16_days_NDVI", lat, lon, ch), chunks):
                pts.update(got)
        s = pd.Series(pts, dtype=float)
        s.index = pd.to_datetime(s.index)
        s = (s.sort_index() * 0.0001)
        s = s[(s >= -0.2) & (s <= 1.0)]
    s = s[s.index >= pd.Timestamp(date.today().year - 3, 9, 1)]
    seasons = []
    for y in range(date.today().year - 3, date.today().year):
        seg = s[(s.index >= pd.Timestamp(y, 9, 1)) & (s.index < pd.Timestamp(y + 1, 9, 1))]
        if len(seg) < 8:
            continue
        crop = bool(seg.max() >= A["land_green_peak"] and seg.max() - seg.min() >= A["land_green_amp"])
        seasons.append(dict(year=f"{y}/{str(y + 1)[2:]}", peak=round(float(seg.max()), 2), low=round(float(seg.min()), 2), crop_like=crop))
    return dict(seasons=seasons, max=round(float(s.max()), 2) if len(s) else None, n=int(len(s)),
                source="nasa:MODIS MOD13Q1 NDVI, 250 m, 16-day")


# ---------------------------------------------------------------------------
# verdict
# ---------------------------------------------------------------------------

def _decide(wc, lc, nd) -> tuple[str, float, list[dict]]:
    why, score = [], 0.0
    crop_years = sum(s["crop_like"] for s in (nd or {}).get("seasons", []))
    n_years = len((nd or {}).get("seasons", []))
    if wc:
        sh = wc["shares"]
        crop, built, water = sh.get(40, 0), sh.get(50, 0), sh.get(80, 0) + sh.get(90, 0)
        why.append(dict(kind="worldcover", centre=wc["centre"], centre_name=wc["centre_name"], crop_share=crop,
                        built_share=built, water_share=water, window_m=wc["window_m"], source=wc["source"]))
        if wc["centre"] == 50 or built >= A["land_block_share"]:
            return "not_farmland", 0.9, why + [dict(kind="rule", rule="built_up", source="assumption:land_block_share")]
        if wc["centre"] == 80 or water >= A["land_block_share"]:
            return "not_farmland", 0.9, why + [dict(kind="rule", rule="water", source="assumption:land_block_share")]
        score += 1.5 if crop >= A["land_crop_strong"] else (1.0 if crop >= A["land_crop_share"] else (0.4 if wc["centre"] == 40 else 0.0))
    if lc:
        why.append(dict(kind="modis_landcover", recent=lc["recent"], recent_name=lc["recent_name"], source=lc["source"]))
        strong_map = bool(wc and wc["shares"].get(40, 0) >= A["land_crop_strong"])
        # a 500 m pixel over scattered rain-fed fields reads 'barren'; it only counts against weaker 10 m evidence
        score += 0.6 if lc["recent"] in (12, 14) else (-0.3 if lc["recent"] in (13, 16, 17) and not strong_map else 0.0)
    if nd and n_years:
        why.append(dict(kind="greenness", crop_years=crop_years, years=n_years, max_ndvi=nd["max"], seasons=nd["seasons"], source=nd["source"]))
        if crop_years >= A["land_green_years"]:
            score += 1.0
        elif nd["max"] is not None and nd["max"] < A["land_never_green"]:
            score -= 1.0
    never_green = bool(nd and nd["max"] is not None and nd["max"] < A["land_never_green"])
    evergreen = bool(nd and n_years and all(s["peak"] >= A["land_evergreen"] for s in nd["seasons"]) and crop_years < A["land_green_years"])
    bare = bool(wc and wc["centre"] == 60)
    if never_green and (bare or (lc and lc["recent"] == 16)):
        return "not_farmland", 0.85, why + [dict(kind="rule", rule="never_green_bare", source="assumption:land_never_green")]
    if score < 1.5 and crop_years >= A["land_green_years"] and not (wc and wc["centre"] == 10):
        # crop cycles seen season after season are the most direct evidence of farming: newly reclaimed land the 2021 map calls bare
        why.append(dict(kind="note", note="newly_cultivated", source=nd["source"]))
        return "farmland", 0.75, why
    if score >= 1.5:
        if n_years and crop_years == 0:
            why.append(dict(kind="note", note="not_cropped_recently", source=nd["source"]))
        return "farmland", min(0.97, 0.6 + 0.15 * score), why
    if score >= 0.8:
        return "uncertain", 0.5, why + [dict(kind="rule", rule="weak_evidence", source="assumption:land_*")]
    if wc and wc["centre"] == 10:
        return "uncertain", 0.5, why + [dict(kind="rule", rule="trees_maybe_orchard", source="quoted:ESA WorldCover class 10")]
    if evergreen:          # desert does not stay green all year without water: young or sparse trees the maps call bare
        return "uncertain", 0.5, why + [dict(kind="rule", rule="evergreen_maybe_orchard", source="assumption:land_evergreen")]
    return ("not_farmland" if score <= 0 and (bare or never_green) else "uncertain"), 0.6, why


TEXT = {
    "farmland": ("The satellites see farmland here.", "الأقمار الصناعية شايفة إن ده أرض زراعية."),
    "not_farmland": ("This does not look like farmland, so AgroTwin will not suggest crops here.",
                     "المكان ده مش باين إنه أرض زراعية، فأجروتوين مش هيقترح زراعة هنا."),
    "uncertain": ("The satellites are not sure this is farmland. Check the pin is on your field.",
                  "الأقمار الصناعية مش متأكدة إن ده أرض زراعية. اتأكد إن الدبوس على أرضك."),
}
RULE_TEXT = {
    "built_up": ("buildings or roads at this spot (ESA WorldCover, 10 m)", "مباني أو طرق في المكان ده (خريطة ESA بدقة ١٠ متر)"),
    "water": ("water at this spot", "مية في المكان ده"),
    "never_green_bare": ("bare land that has not turned green once in three years of NASA MODIS images",
                         "أرض جرداء ما اخضرّتش ولا مرة في صور ناسا لآخر ٣ سنين"),
    "weak_evidence": ("the maps and the greenness record do not agree", "الخرايط وصور الخضرة مش متفقين"),
    "evergreen_maybe_orchard": ("green all year without crop seasons: probably an orchard, which AgroTwin's field-crop plans do not cover",
                                "خضرا طول السنة من غير مواسم زرع: غالبًا جنينة فاكهة، وخطط أجروتوين للمحاصيل الحقلية"),
    "trees_maybe_orchard": ("tree cover: could be an orchard, which AgroTwin's field-crop plans do not cover",
                            "أشجار: ممكن تكون جنينة فاكهة، وخطط أجروتوين للمحاصيل الحقلية"),
}


NOTE_TEXT = {"newly_cultivated": ("newly cultivated: crop seasons every year in NASA greenness images, though the 2021 map shows no farmland",
                                 "أرض متزرعة جديد: مواسم زرع كل سنة في صور ناسا، رغم إن خريطة ٢٠٢١ ما كانتش شايفاها زراعية"),
             "not_cropped_recently": ("no crop seen in the last three seasons (fallow, or rain-fed in dry years)",
                                     "مفيش زرع ظاهر في آخر ٣ مواسم (أرض بور أو مطرية في سنين جافة)")}


SOURCES_VERSION = 1   # bump only when what is fetched changes; rule changes re-use the cached satellite answers


def verdict_from(out: dict, errors: dict, lat: float, lon: float, checked: str | None = None, elapsed: float = 0.0) -> dict:
    """The verdict is always recomputed from the satellite answers, so a change of rule never needs a new download."""
    if out.get("worldcover"):                       # JSON turns the class codes into strings
        out = dict(out, worldcover=dict(out["worldcover"], shares={int(k): v for k, v in out["worldcover"]["shares"].items()}))
    verdict, conf, why = _decide(out.get("worldcover"), out.get("modis_landcover"), out.get("greenness"))
    rules = [w["rule"] for w in why if w["kind"] == "rule"] + [w["note"] for w in why if w["kind"] == "note"]
    rt = {**RULE_TEXT, **NOTE_TEXT}
    return dict(verdict=verdict, confidence=round(conf, 2), available=True, lat=lat, lon=lon, evidence=why,
                sources_answered=sorted(out), sources_failed=errors,
                text=dict(en=TEXT[verdict][0] + (" Note: " + "; ".join(rt[r][0] for r in rules) + "." if rules else ""),
                          ar=TEXT[verdict][1] + (" ملاحظة: " + "؛ ".join(rt[r][1] for r in rules) + "." if rules else "")),
                assumptions=[dict(name=k, value=v[0], meaning=v[1], source=f"assumption:{k}") for k, v in ASSUMPTIONS.items()],
                elapsed_s=round(elapsed, 1), checked=checked or str(date.today()), version=VERSION)


def check(lat: float, lon: float, ndvi_cached=None, offline: bool = False) -> dict:
    """Satellite answers are cached per point (data/cache/land_<lat>_<lon>.json); each source can fail on its own and the
    verdict says which ones answered."""
    key = f"{lat:.4f}_{lon:.4f}"
    path = CACHE / f"land_{key}.json"
    if path.exists():
        hit = json.loads(path.read_text())
        if hit.get("sources_version") == SOURCES_VERSION:
            return verdict_from(hit["sources"], hit.get("errors", {}), lat, lon, hit.get("checked"))
    if offline:
        return dict(verdict="unknown", available=False, reason="offline and not checked before", version=VERSION)
    t0 = time.time()
    out, errors = {}, {}
    jobs = dict(worldcover=lambda: worldcover(lat, lon), modis_landcover=lambda: modis_landcover(lat, lon),
                greenness=lambda: ndvi_recent(lat, lon, ndvi_cached))
    pool = ThreadPoolExecutor(max_workers=3)
    try:
        futs = {k: pool.submit(f) for k, f in jobs.items()}
        try:
            out["worldcover"] = futs["worldcover"].result(timeout=40)
            sh = out["worldcover"]["shares"]
            if out["worldcover"]["centre"] in (50, 80) or sh.get(50, 0) >= A["land_block_share"] or sh.get(80, 0) + sh.get(90, 0) >= A["land_block_share"]:
                futs = {}               # decisive: answer now, let the slower lookups finish unobserved
        except Exception as exc:  # noqa: BLE001
            errors["worldcover"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        futs.pop("worldcover", None)
        # both maps say cropland (10 m and 500 m, two independent classifiers): decisive without the slower greenness record
        if "modis_landcover" in futs and "worldcover" in out and out["worldcover"]["shares"].get(40, 0) >= A["land_crop_strong"]:
            try:
                out["modis_landcover"] = futs.pop("modis_landcover").result(timeout=40)
                if out["modis_landcover"]["recent"] in (12, 14):
                    futs.pop("greenness", None)
            except Exception as exc:  # noqa: BLE001
                errors["modis_landcover"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        for k, f in futs.items():
            try:
                out[k] = f.result(timeout=75)
            except Exception as exc:  # noqa: BLE001 — one source down must not hide the others
                errors[k] = f"{type(exc).__name__}: {str(exc)[:120]}"
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if not out:
        return dict(verdict="unknown", available=False, reason="no land-cover source answered", errors=errors, version=VERSION)
    res = verdict_from(out, errors, lat, lon, elapsed=time.time() - t0)
    decisive = res["verdict"] == "not_farmland" and "worldcover" in out and len(out) == 1
    if len(out) >= 2 or decisive:          # do not cache answers from a single source (unless the 10 m map is decisive)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(sources=out, errors=errors, checked=res["checked"], sources_version=SOURCES_VERSION,
                                       verdict_when_saved=res["verdict"]), ensure_ascii=False))
        tmp.replace(path)
    return res
