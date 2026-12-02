"""AgroTwin API: from the sky to the land.

    ./run.sh               → http://127.0.0.1:8000
    VERDEX_OFFLINE=1       cache only (stage mode)
    AGROTWIN_TOKEN=...     bearer token the Scout must send to /api/scout/run (default: verdex-demo)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi import Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
import contract
import council
import data_sources as ds
import fieldcard
import outlook
import pulse
import planner
import plan_agent
import chat
import unique
import disease
import econ
import fusion as fu
import history
import landcheck
import rules
import community
import store
import replay as rp
import report
import scout
import soil as soilmod
import waterbalance as wb
from crops import CROPS, DISEASE_CLASSES, FALLOW, FAMILY_AR, FEDDAN_HA, family
from robot import Robot

ROOT = Path(__file__).resolve().parent.parent
from paths import DATA
# Secrets (e.g. ANTHROPIC_API_KEY) come from agrotwin/.env, which git ignores. Never commit a key.
if (ROOT / ".env").exists():
    for _line in (ROOT / ".env").read_text().splitlines():
        _k, _, _v = _line.strip().partition("=")
        if _k and not _k.startswith("#") and _v and _k not in os.environ:
            os.environ[_k.strip()] = _v.strip().strip('"').strip("'")
OFFLINE = os.environ.get("VERDEX_OFFLINE") == "1"
# The Scout must send this bearer token. Locally it defaults to "verdex-demo"; on the public cloud deployment there is no
# default, so robot uploads stay switched off until AGROTWIN_TOKEN is set in the Vercel environment.
TOKEN = os.environ.get("AGROTWIN_TOKEN") or (None if os.environ.get("VERCEL") else "verdex-demo")
SITES = {s["id"]: s for s in json.loads((DATA / "sites.json").read_text())}

app = FastAPI(title="AgroTwin")
robot = Robot()
_sites: dict = {}
_site_locks: dict = {}
_locks_guard = threading.Lock()
_jobs: dict = {}
_wx_cache: dict = {}
_result_cache: dict = {}

def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.floating, float)):
        return None if np.isnan(o) else round(float(o), 4)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o

# ---------------------------------------------------------------------------
# sites (non-blocking; slow sources load in the background)
# ---------------------------------------------------------------------------

def _key_lock(key) -> threading.Lock:
    with _locks_guard:
        return _site_locks.setdefault(key, threading.Lock())

def site(lat: float, lon: float) -> dict:
    key = (round(lat, 3), round(lon, 3))
    if key in _sites:
        return _sites[key]
    with _key_lock(key):
        if key not in _sites:
            try:
                s = ds.load_site(*key, offline=OFFLINE, wait_for_soil=False)
            except FileNotFoundError:
                raise HTTPException(404, "This point is not cached and the app is in offline mode.")
            except Exception as exc:
                raise HTTPException(502, f"NASA POWER request failed: {exc}")
            s["lat"], s["lon"] = key
            _sites[key] = s
            if not OFFLINE:
                _start_background(key)
        return _sites[key]

def _start_background(key):
    lat, lon = key
    job = _jobs.setdefault(key, {})
    if "soil" not in job:
        if ds.soil_cached(lat, lon):
            job["soil"] = "done"
        else:
            job["soil"] = "loading"

            def soil_job():
                got = ds.soilgrids(lat, lon)
                if got.get("fallback"):
                    job["soil"] = "failed"
                else:
                    _sites[key]["soil"] = got
                    _result_cache.clear()
                    job["soil"] = "done"
            threading.Thread(target=soil_job, daemon=True).start()
    for nm, fn, product in (("ndvi", ds.modis_ndvi, "MOD13Q1"), ("et", ds.modis_et, "MOD16A2GF")):
        if nm in job:
            continue
        if ds.modis_cached(product, lat, lon) > 50:
            job[nm] = {"state": "done"}
            continue
        prog = {"state": "loading", "done": 0, "total": 0}
        job[nm] = prog

        def run(fn=fn, prog=prog):
            try:
                fn(lat, lon, progress=prog)
                prog["state"] = "done"
            except Exception as exc:
                prog["state"], prog["error"] = "failed", str(exc)[:200]
        threading.Thread(target=run, daemon=True).start()

def site_meta(lat, lon) -> dict:
    for s in SITES.values():
        if abs(s["lat"] - lat) < 1e-3 and abs(s["lon"] - lon) < 1e-3:
            return s
    return dict(id=f"pin_{lat:.3f}_{lon:.3f}".replace("-", "m"), name=f"{lat:.3f}, {lon:.3f}",
                name_ar=f"{lat:.3f}، {lon:.3f}", lat=lat, lon=lon, irrigated=True, existing=["wheat", "maize"])

@app.get("/api/sites")
def sites():
    return list(SITES.values())

@app.get("/api/site/status")
def site_status(lat: float, lon: float):
    key = (round(lat, 3), round(lon, 3))
    job = _jobs.get(key, {})
    return dict(soil=job.get("soil", "done" if ds.soil_cached(*key) else "missing"),
                ndvi=job.get("ndvi", {"state": "done" if ds.modis_cached("MOD13Q1", *key) else "missing"}),
                et=job.get("et", {"state": "done" if ds.modis_cached("MOD16A2GF", *key) else "missing"}))

@app.get("/api/crops")
def crops():
    prices = econ.load_prices()
    return _clean(dict(crops=CROPS, fallow=FALLOW, families_ar=FAMILY_AR, disease_classes=DISEASE_CLASSES,
                       prices=prices, assumptions=config.table(), soil_classes=soilmod.NAMES,
                       crop_sources=__import__("crops").SRC))

@app.get("/api/site")
def site_info(lat: float, lon: float):
    s = site(lat, lon)
    w = s["weather"]
    meta = site_meta(s["lat"], s["lon"])
    out = dict(lat=s["lat"], lon=s["lon"], elev=s["elev"], soil=s["soil"], meta=meta,
               soil_class=soilmod.classify(s["soil"]), climate=history.climate_summary(w))
    sources = [dict(name="NASA POWER daily weather (T, RH, rain, solar, wind)", status="ok", tag="nasa:POWER",
                    detail=f"{out['climate']['first']} → {out['climate']['last']}"),
               dict(name="Root-zone soil wetness (POWER GWETROOT, MERRA-2)", status="ok", tag="nasa:POWER GWETROOT",
                    detail="danger windows; stand-in until SMAP is connected")]
    try:
        ndvi = ds.modis_ndvi(s["lat"], s["lon"], offline=True)
    except Exception:
        ndvi = pd.Series(dtype=float)
    if len(ndvi):
        out["ndvi"] = dict(dates=[str(d.date()) for d in ndvi.index], values=ndvi.round(3).tolist(),
                           seasons=history.ndvi_seasons(ndvi), source="nasa:MODIS MOD13Q1")
        sources.append(dict(name="MODIS MOD13Q1 NDVI (250 m, 16-day)", status="ok", tag="nasa:MODIS MOD13Q1",
                            detail=f"{len(ndvi)} composites via ORNL DAAC"))
    else:
        sources.append(dict(name="MODIS MOD13Q1 NDVI (250 m, 16-day)", status="missing", tag="nasa:MODIS MOD13Q1",
                            detail="not cached (offline mode)" if OFFLINE else "downloading in the background…"))
    try:
        et = ds.modis_et(s["lat"], s["lon"], offline=True)
    except Exception:
        et = pd.Series(dtype=float)
    if len(et):
        out["mod16"] = dict(dates=[str(d.date()) for d in et.index], values=et.round(1).tolist(), source="nasa:MODIS MOD16A2GF")
        sources.append(dict(name="MODIS MOD16A2GF actual ET (500 m, 8-day)", status="ok", tag="nasa:MODIS MOD16A2GF",
                            detail=f"{len(et)} composites via ORNL DAAC"))
    else:
        sources.append(dict(name="MODIS MOD16A2GF actual ET (500 m, 8-day)", status="missing", tag="nasa:MODIS MOD16A2GF",
                            detail="not cached (offline mode)" if OFFLINE else "downloading in the background…"))
    for nm, label in (("smap", "SMAP L4 root-zone soil moisture (9 km)"), ("imerg", "GPM IMERG Final daily rain (0.1°)")):
        ser = ds.earthdata_series(nm, s["lat"], s["lon"])
        if ser is not None:
            out[nm] = dict(dates=[str(d.date()) for d in ser.index], values=ser.round(3).tolist())
            sources.append(dict(name=label, status="ok", tag=f"nasa:{nm.upper()}", detail=f"{len(ser)} days"))
        else:
            sources.append(dict(name=label, status="login", tag=f"nasa:{nm.upper()}",
                                detail="needs an Earthdata login: scripts/fetch_earthdata.py"))
    soil_state = _jobs.get((s["lat"], s["lon"]), {}).get("soil")
    sources.append(dict(name="Soil texture (SoilGrids 2.0, ISRIC)", status="fallback" if s["soil"].get("fallback") else "ok",
                        tag="quoted:https://soilgrids.org",
                        detail=s["soil"]["source"] + (" — loading in the background…" if soil_state == "loading" else "")))
    out["sources"] = sources
    out["danger"] = history.danger_windows(w, ndvi if len(ndvi) else None)
    return _clean(out)

# ---------------------------------------------------------------------------
# simulate: the main result
# ---------------------------------------------------------------------------

class SimRequest(BaseModel):
    lat: float
    lon: float
    existing: list[str] = Field(default_factory=lambda: ["wheat", "rice"])
    candidates: list[str] = Field(default_factory=lambda: list(CROPS))
    weights: dict = Field(default_factory=lambda: dict(water=1, soil=1, profit=1, risk=1))
    rain_mult: float = 1.0
    temp_offset: float = 0.0
    price_mult: float = 1.0
    irrigated: bool | None = None
    water_cap_m3: dict | None = None
    price_overrides: dict = {}
    soil_class: str | None = None
    use_scout: bool = True
    scout_run_ids: list[str] | None = None
    irrigation_dates: list[str] | None = None
    salinity_ece: float = 0.0
    canal_short_prob: float | None = None
    land_lat: float | None = None          # the exact point the farmer tapped (the site itself is rounded to ~100 m)
    land_lon: float | None = None
    land_check: str = "on"                 # on | approximate (governorate-level location: not checked) | override (farmer insists)

# ---------------------------------------------------------------------------
# Is it farmland? (backend/landcheck.py) — no crop advice on towns, water or desert
# ---------------------------------------------------------------------------

_land_by_site: dict = {}

def _land_ndvi(lat, lon):
    try:
        s = ds.modis_ndvi(round(lat, 3), round(lon, 3), offline=True)
        return s if len(s.dropna()) >= 60 else None
    except Exception:
        return None

def land_for(lat: float, lon: float, land_lat=None, land_lon=None) -> dict:
    """Verdict for the exact tapped point when given (remembered for its site), else the site's last verdict, else the site."""
    key = (round(lat, 3), round(lon, 3))
    if land_lat is not None and land_lon is not None:
        res = landcheck.check(round(land_lat, 4), round(land_lon, 4), _land_ndvi(land_lat, land_lon), OFFLINE)
        if res.get("available"):
            _land_by_site[key] = res
        return res
    if key in _land_by_site:
        return _land_by_site[key]
    res = landcheck.check(round(lat, 4), round(lon, 4), _land_ndvi(lat, lon), OFFLINE)
    if res.get("available"):
        _land_by_site[key] = res
    return res

def _land_summary(land: dict, mode: str) -> dict:
    if mode == "approximate":
        return dict(verdict="not_checked", reason="approximate location (governorate)", source="user input",
                    text=dict(en="Approximate location: tap your exact field on the map to check the land.",
                              ar="مكان تقريبي: دوس على أرضك بالظبط في الخريطة عشان نتأكد إنها أرض زراعية."))
    out = {k: land.get(k) for k in ("verdict", "confidence", "text", "sources_answered", "sources_failed", "checked")}
    out["overridden"] = mode == "override" and land.get("verdict") != "farmland"
    out["source"] = "computed: ESA WorldCover 10 m + nasa:MODIS MCD12Q1 + nasa:MODIS MOD13Q1 (backend/landcheck.py, qa/LANDCHECK.md)"
    return out

@app.get("/api/land")
def land_ep(lat: float, lon: float):
    return land_for(lat, lon, lat, lon)

def _wx(s, rain_mult, temp_offset):
    """Replay weather for every window, warmed to this season's climate (backtest-proven), then
    the user's what-if scenario on top."""
    k = (s["lat"], s["lon"], round(rain_mult, 3), round(temp_offset, 2), id(s["weather"]), config.A["climate_adjust"])
    if k not in _wx_cache:
        w = s["weather"]
        if rain_mult != 1.0 or temp_offset != 0.0:
            w = ds.apply_climate_shift(w, s["lat"], s["elev"], temp_offset, rain_mult)
        years = wb.windows(s["weather"])
        if config.A["climate_adjust"]:
            target = fu.season_start().year
            _wx_cache[k] = wb.weather_matrices_adjusted(w, years, s["lat"], s["elev"], target,
                                                        wb.site_warming_trend(s["weather"]))
        else:
            _wx_cache[k] = wb.weather_matrices(w, years)
    return _wx_cache[k]

def sigma_model_for(site_id, s, plan, wx, soil_class, irrigated) -> dict:
    """Per-site model-error σ, calibrated by the twin experiment and cached on disk."""
    rot = rp.existing_rotation(plan)
    p = ds.CACHE / f"fusion_sigma_{site_id}_{'-'.join(rot[:2])}.json"
    if p.exists():
        return json.loads(p.read_text())
    res = rp.run(wx, rp.Plan(existing=plan.existing, irrigated=False, soil_class=soil_class), econ.load_prices(),
                 s["soil"].get("clay", 35) or 35)
    wet = wb.simulate([rot], wx, soil_class, False, None, keep_wetness_days=365)["wet"][0]
    cal = fu.calibrate_sigma_model(wet, res["_all"][0]["_season1"])
    p.write_text(json.dumps(cal))
    return cal

def _sightings(runs) -> dict:
    lo = config.A["vision_min_conf"]
    c = dict(healthy=0, diseased=0, unknown=0)
    fams = {}
    items = [(d["label"], d["confidence"]) for d in robot.detections if d.get("known", True)]
    for r in runs:
        for p in r["points"]:
            ph = p.get("plant_health") or {}
            if ph.get("class"):
                items.append((ph["class"], ph.get("confidence", 0)))
    for label, conf in items:
        fam, pretty, is_dis = DISEASE_CLASSES.get(label, (None, label, False))
        if conf < lo:
            c["unknown"] += 1
        elif is_dis:
            c["diseased"] += 1
            if fam:
                fams[fam] = pretty
        else:
            c["healthy"] += 1
    n = sum(c.values())
    share, min_n = config.A["vision_alert"]
    return dict(counts=c, n=n, families=fams, model=disease._info.get("file", "v2_deit3.pt (DeiT-III small)"),
                alert=bool(n >= min_n and c["diseased"] / max(n, 1) >= share),
                note="Sightings are observations, not diagnoses.")

def _fingerprint(req: SimRequest, s) -> str:
    d = req.model_dump()
    d["_soil"] = s["soil"].get("source")
    d["_det"] = len(robot.detections)
    return hashlib.sha1(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()

@app.post("/api/simulate")
def simulate(req: SimRequest):
    t0 = time.time()
    s = site(req.lat, req.lon)
    meta = site_meta(s["lat"], s["lon"])
    irrigated = meta.get("irrigated", True) if req.irrigated is None else req.irrigated
    soil_class = req.soil_class or soilmod.classify(s["soil"])
    site_id = meta["id"]

    runs = []
    if req.use_scout:
        ids = req.scout_run_ids if req.scout_run_ids is not None else [r["run_id"] for r in scout.list_runs(site_id)]
        runs = scout.load_runs(site_id, ids)
    key = _fingerprint(req, s) + "|" + ",".join(r["run_id"] for r in runs)
    if key in _result_cache:
        return _result_cache[key]
    land = {} if req.land_check == "approximate" else land_for(s["lat"], s["lon"], req.land_lat, req.land_lon)
    if req.land_check == "on" and land.get("verdict") == "not_farmland":
        raise HTTPException(409, dict(code="not_farmland", message=land["text"]["en"], land=land))

    sight = _sightings(runs)
    site_rules = rules.for_site(s["lat"], s["lon"], soil_class)
    plan = rp.Plan(existing=tuple(req.existing[:2]) if len(req.existing) >= 2 else (req.existing[0], FALLOW),
                   candidates=req.candidates, weights=req.weights, irrigated=irrigated, excluded=site_rules["exclude"],
                   water_cap_m3=req.water_cap_m3 if irrigated else None,
                   rain_mult=req.rain_mult, temp_offset=req.temp_offset, price_mult=req.price_mult,
                   price_overrides=req.price_overrides, disease_families=sight["families"], soil_class=soil_class,
                   salinity_ece=req.salinity_ece, canal_short_prob=req.canal_short_prob)
    wx = _wx(s, req.rain_mult, req.temp_offset)
    prices = econ.load_prices()
    clay = s["soil"].get("clay", 35) or 35

    fusion_block = dict(used=False, reason="no_runs" if not runs else None)
    weights = None
    truth_year = None
    if runs:
        cal = scout.latest_calibration(site_id)
        sim_runs = [r for r in runs if r["mode"] == "SIMULATED"]
        if sim_runs:
            cal = json.loads((scout._site_dir(site_id) / f"cal_sim_{site_id}.json").read_text())
            truth_year = sim_runs[-1].get("truth_year")
            runs = sim_runs[-1:]          # one hidden year at a time
        try:
            sig = sigma_model_for(site_id, s, plan, wx, soil_class, irrigated) if not irrigated else None
            fb = fu.fuse(runs, cal, rp.existing_rotation(plan), wx, soil_class, irrigated, req.irrigation_dates,
                         sigma_model=sig["sigma_model"] if sig else None)
            if sig:
                fb["sigma_calibration"] = sig
            weights = np.asarray(fb.pop("weights"), dtype=float)
            if truth_year in wx["years"]:
                # The hidden year must not vote for itself: that is the twin experiment.
                weights[wx["years"].index(truth_year)] = 0
                weights = weights / weights.sum()
                fb["ess"] = float(1 / (weights ** 2).sum())
            fb["weights_by_year"] = {int(y): round(float(w), 4) for y, w in zip(wx["years"], weights)}
            fusion_block = fb
        except fu.FusionRefused as exc:
            fusion_block = dict(used=False, refused=str(exc))
    try:
        res = rp.run(wx, plan, prices, clay, fusion_weights=weights)
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    shown = res["rotations"]
    ctx = dict(pool_size=res["pool_size"], prices=prices, fusion_used=weights is not None,
               smap=ds.earthdata_series("smap", s["lat"], s["lon"]) is not None,
               soil_fallback=bool(s["soil"].get("fallback")), irrigated=irrigated, clay=clay,
               lat=s["lat"], lon=s["lon"], disease_seen=bool(sight["families"]),
               cap_binding=any(m.get("unmet_share", 0) > 0.05 for m in shown))
    existing_m = shown[0]
    rot_out = []
    for i, m in enumerate(shown):
        m = dict(m)
        m["label"] = dict(en=report.label(m["seq"], "en"), ar=report.label(m["seq"], "ar"))
        m["text"] = report.rotation_text(m, i, existing_m, ctx)
        m["per_ha"] = dict(water_m3=round(m["water_m3"]["median"] / FEDDAN_HA),
                           profit=round(m["profit"]["median"] / FEDDAN_HA), source="computed:per feddan ÷ 0.42")
        if weights is not None:
            j = res["_index"][i]
            m["unweighted"] = dict(season1_profit=m["season1_profit_unweighted"])
            if truth_year in wx["years"]:
                k = wx["years"].index(truth_year)
                m["truth"] = dict(year=truth_year, profit=float(res["_all"][j]["_profit_yr"][k]),
                                  season1_profit=float(res["_all"][j]["_season1"][k]), source="computed:hidden year")
        rot_out.append(m)
    if weights is not None:
        top = rot_out[0]
        fusion_block["range_width"] = dict(
            without_scout=top["unweighted"]["season1_profit"]["p90"] - top["unweighted"]["season1_profit"]["p10"],
            with_scout=top["season1_profit"]["p90"] - top["season1_profit"]["p10"],
            metric="this season's profit, current rotation", unit="EGP/feddan", source="computed",
            note="Scout readings narrow this season only; 3-year ranges stay on history alone.")
        fusion_block["bias_check"] = dict(n_overlap_days=0, mean_gap=None, applied=False,
                                          note="SMAP not connected" if not ctx["smap"] else "see validation")
    modes = sorted({r["mode"] for r in runs}) if weights is not None else []
    out = dict(
        site=dict(id=site_id, name=meta.get("name"), name_ar=meta.get("name_ar"), lat=s["lat"], lon=s["lon"],
                  irrigated=irrigated, soil_class=soil_class, soil=s["soil"]),
        mode=modes[0] if len(modes) == 1 else ("MIXED" if modes else "NONE"),
        scenario=dict(rain_mult=req.rain_mult, temp_offset_c=req.temp_offset, price_mult=req.price_mult,
                      source="user input"),
        weights=req.weights, years=res["years"], pool_size=res["pool_size"],
        climate=dict(adjusted=bool(wx.get("adjusted_to")), adjusted_to=wx.get("adjusted_to"),
                     tmax_trend_per_decade=wx.get("trend_per_decade"),
                     source="computed:nasa:POWER T2M_MAX linear trend; qa/BACKTEST.md"),
        rotations=rot_out, order=res["order"], no_clear_winner=res["no_clear_winner"],
        fusion=fusion_block, scout_summary=sight,
        blind_spots=report.blind_spots(rot_out, ctx),
        land=_land_summary(land, req.land_check),
        rules=dict(governorate=site_rules["governorate"], not_suggested=site_rules["exclude"],
                   current_conflicts={c: site_rules["exclude"][c] for c in req.existing[:2] if c in site_rules["exclude"]}),
        elapsed_s=round(time.time() - t0, 2),
    )
    out = _clean(out)
    _result_cache[key] = out
    if len(_result_cache) > 200:
        _result_cache.pop(next(iter(_result_cache)))
    return out

# ---------------------------------------------------------------------------
# v1 contract (shared with the AgroTwin repo by Yaseen Abdelal)
# ---------------------------------------------------------------------------

class V1Request(SimRequest):
    lang: str = "en"

@app.post("/api/v1/result")
def v1_result(req: V1Request):
    res = simulate(SimRequest(**req.model_dump(exclude={"lang"})))
    doc = contract.to_v1(res, req.lang)
    errs = contract.validate(doc)
    if errs:
        raise HTTPException(500, f"contract violation: {errs[:3]}")
    return doc

# ---------------------------------------------------------------------------
# Looking ahead: 16-day irrigation planner + seasonal outlook (Open-Meteo, non-NASA, disclosed)
# ---------------------------------------------------------------------------

@app.get("/api/ahead")
def ahead(lat: float, lon: float, winter: str = "wheat", summer: str = "rice"):
    s = site(lat, lon)
    meta = site_meta(s["lat"], s["lon"])
    sc = soilmod.classify(s["soil"])
    rot = (winter or FALLOW, summer or FALLOW) * wb.YEARS
    if wb.calendar(rot) is None:
        raise HTTPException(422, "rotation does not fit the calendar")
    return _clean(dict(plan=outlook.irrigation_plan(s, rot, sc, meta.get("irrigated", True), OFFLINE),
                       seasonal=outlook.seasonal(s, OFFLINE)))

# ---------------------------------------------------------------------------
# Unique 1: time machine — the field's past seasons read from MODIS, replayed
# ---------------------------------------------------------------------------

@app.get("/api/timemachine")
def timemachine(lat: float, lon: float, winter: str = "wheat", summer: str = "rice"):
    res = simulate(SimRequest(lat=lat, lon=lon, existing=[winter, summer], use_scout=False))
    s = site(lat, lon)
    top = next(r for r in res["rotations"] if r["rotation_id"] == res["order"][0])
    if top["rotation_id"] == "existing":
        top = next(r for r in res["rotations"] if r["rotation_id"] != "existing")
    try:
        ndvi = ds.modis_ndvi(s["lat"], s["lon"], offline=True)
    except Exception:
        ndvi = None
    plan = rp.Plan(existing=(winter, summer), irrigated=res["site"]["irrigated"], soil_class=res["site"]["soil_class"])
    out = unique.time_machine(s["weather"], ndvi, rp.existing_rotation(plan), tuple(top["seq"]),
                              res["site"]["soil_class"], res["site"]["irrigated"], econ.load_prices(), rp.effective_overrides(plan))
    out["suggested_label"] = top["label"]
    out["existing_label"] = res["rotations"][0]["label"]
    return _clean(out)

# ---------------------------------------------------------------------------
# Field Pulse — our trained model (backend/pulse.py, qa/PULSE.md)
# ---------------------------------------------------------------------------

@app.get("/api/pulse")
def pulse_ep(lat: float, lon: float):
    s = site(lat, lon)
    try:
        ndvi = ds.modis_ndvi(s["lat"], s["lon"], offline=True)
    except Exception:
        ndvi = None
    return _clean(pulse.field_pulse(ndvi, s["weather"], s["lat"]))

@app.get("/api/pulse/report")
def pulse_report():
    p = ROOT / "qa" / "PULSE.json"
    return json.loads(p.read_text()) if p.exists() else {}

# ---------------------------------------------------------------------------
# Plan Mode engine (backend/planner.py)
# ---------------------------------------------------------------------------

class PlanReq(BaseModel):
    lat: float
    lon: float
    profile: dict = {}

def make_plan_for(lat: float, lon: float, profile: dict) -> dict:
    s = site(lat, lon)
    meta = site_meta(s["lat"], s["lon"])
    irrigated = meta.get("irrigated", True) if profile.get("irrigated") is None else bool(profile["irrigated"])
    soil_class = soilmod.classify(s["soil"])
    try:
        ndvi = ds.modis_ndvi(s["lat"], s["lon"], offline=True)
    except Exception:
        ndvi = None
    try:
        ps = pulse.field_pulse(ndvi, s["weather"], s["lat"])
        ps = {k: ps.get(k) for k in ("available", "latest_image", "latest_ndvi", "normal_now", "latest_check", "send_scout", "source")}
    except Exception:
        ps = None
    site_rules = rules.for_site(s["lat"], s["lon"], soil_class)
    out = planner.make_plan(s, _wx(s, 1.0, 0.0), dict(profile, _excluded=site_rules["exclude"]), econ.load_prices(), soil_class, irrigated,
                            s["soil"].get("clay", 35) or 35, ndvi, ps)
    out["rules"] = dict(governorate=site_rules["governorate"], not_suggested=site_rules["exclude"])
    out["site"] = dict(name=meta.get("name"), name_ar=meta.get("name_ar"), lat=s["lat"], lon=s["lon"], irrigated=irrigated, soil_class=soil_class)
    return _clean(out)

@app.post("/api/plan")
def plan_ep(req: PlanReq):
    try:
        return make_plan_for(req.lat, req.lon, req.profile)
    except ValueError as e:
        raise HTTPException(422, str(e))

class PlanChatReq(BaseModel):
    text: str
    lang: str = "ar"
    lat: float
    lon: float
    sid: str | None = None
    located: bool = False          # the farmer confirmed the field location (GPS, governorate or map pick) with this message
    place: str | None = None
    precise: bool = False          # GPS or a map tap (checked for farmland); a governorate name is approximate
    land_lat: float | None = None
    land_lon: float | None = None
    override_land: bool = False

_plan_cache: dict = {}

@app.post("/api/plan/chat")
def plan_chat(req: PlanChatReq):
    def mk(profile):
        key = json.dumps([round(req.lat, 3), round(req.lon, 3), profile], sort_keys=True, default=str)
        if key not in _plan_cache:
            _plan_cache[key] = make_plan_for(req.lat, req.lon, profile)
            if len(_plan_cache) > 64:
                _plan_cache.pop(next(iter(_plan_cache)))
        return _plan_cache[key]
    land = None
    if req.located and req.precise:
        land = land_for(req.lat, req.lon, req.land_lat if req.land_lat is not None else req.lat,
                        req.land_lon if req.land_lon is not None else req.lon)
        if land.get("verdict") == "not_farmland" and not req.override_land:
            ar = req.lang == "ar" or any("\u0600" <= c <= "\u06ff" for c in req.text)
            reply = land["text"]["ar" if ar else "en"] + (" دوس على أرضك بالظبط في الخريطة، أو استخدم موقعك وانت واقف فيها." if ar else
                                                           " Tap your exact field on the map, or use your location while standing in it.")
            return _clean(dict(sid=req.sid, reply=reply, lang="ar" if ar else "en", engine="rules", tools=[], profile={},
                               plan=None, next_question="location", land=land))
    out = plan_agent.turn(req.sid, req.text.strip()[:500], req.lang, mk, located=req.located,
                          place=(req.place or "")[:80] or None, lat=req.lat, lon=req.lon)
    if land is not None:
        out["land"] = _land_summary(land, "override" if req.override_land else "on")
        if land.get("verdict") == "uncertain":
            out["reply"] = land["text"]["ar" if out.get("lang") == "ar" else "en"] + " " + out["reply"]
    elif req.located:
        out["land"] = _land_summary({}, "approximate")
    return _clean(out)

# ---------------------------------------------------------------------------
# Field alerts (Field Pulse → spoken alert) and the outcome log (labels for the next models)
# ---------------------------------------------------------------------------

@app.get("/api/alerts")
def alerts(lat: float, lon: float, lang: str = "ar"):
    p = pulse_ep(lat, lon)
    out = []
    if p.get("available") and p.get("send_scout"):
        c = p.get("latest_check") or {}
        text = ("تنبيه من أجروتوين: آخر صورة قمر صناعي لأرضك أقل من اللي الجو يفسّره. لفّ على الأرض أو ابعت الروبوت يكشف على الورق والملوحة."
                if lang == "ar" else "AgroTwin alert: the latest satellite image of your field is below what the weather explains. Walk the field or send the Scout to check leaves and salinity.")
        out.append(dict(kind="field_pulse", date=c.get("date"), observed=c.get("observed"), expected=c.get("expected"), low=c.get("low"),
                        text=text, speak=dict(endpoint="/api/speak", text=text, lang=lang), source=p.get("source")))
    return dict(alerts=out, checked=p.get("latest_image"), note="Delivery by SMS/WhatsApp needs a messaging account; the text and voice note are ready to send.")

class Outcome(BaseModel):
    lat: float
    lon: float
    season: str
    crop: str
    sow_date: str | None = None
    yield_t_per_feddan: float | None = None
    notes: str | None = None
    consent: bool = False

@app.post("/api/outcomes")
def outcomes(o: Outcome):
    if not o.consent:
        raise HTTPException(400, "consent required: outcomes are stored only with the farmer's permission")
    d = DATA / "outcomes"
    d.mkdir(parents=True, exist_ok=True)
    rec = o.model_dump() | dict(received=time.strftime("%Y-%m-%dT%H:%M:%S"))
    with open(d / "outcomes.jsonl", "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    n = sum(1 for _ in open(d / "outcomes.jsonl"))
    return dict(stored=True, total=n, use="labels for the crop-type detector and Field Pulse yield link (stored locally, never uploaded)")

@app.get("/api/ai/status")
def ai_status():
    import llm
    st = llm.status()
    st["mode"] = (f"{st['provider']} runs the conversation and calls the AgroTwin engines" if st["active"] else
                  (f"offline engine: {st['provider']} unavailable ({st['last_error']})" if st["provider"] else
                   "offline engine (keyword understanding); add an API key to agrotwin/.env for full conversation"))
    return st

@app.get("/api/prithvi/status")
def prithvi_status():
    import prithvi
    return prithvi.status()

# ---------------------------------------------------------------------------
# Voice assistant: speech in → AgroTwin tools → speech out (backend/chat.py)
# ---------------------------------------------------------------------------

class ChatReq(BaseModel):
    text: str
    lang: str = "ar"
    lat: float
    lon: float
    winter: str | None = "wheat"
    summer: str | None = "rice"
    history: list[dict] = []

def _chat_api() -> dict:
    def _fc(lat, lon):
        s = site(lat, lon)
        return outlook.forecast16(s["lat"], s["lon"], OFFLINE)
    return dict(
        simulate=lambda lat, lon, ex: simulate(SimRequest(lat=lat, lon=lon, existing=ex, use_scout=False)),
        ahead=ahead, forecast=_fc, pulse=pulse_ep, prices=econ.load_prices(), timemachine=timemachine, robot=robot_state)

@app.post("/api/chat")
def chat_ep(req: ChatReq):
    ctx = dict(lat=req.lat, lon=req.lon, winter=req.winter or "wheat", summer=req.summer or "rice")
    return _clean(chat.answer(req.text.strip()[:500], req.lang, ctx, req.history, _chat_api()))

_whisper = {}

@app.post("/api/stt")
async def stt(file: UploadFile = File(...), lang: str = "ar"):
    """Local speech-to-text (faster-whisper, runs on this laptop; no audio leaves the machine).
    The browser's own recogniser is tried first; this is the fallback."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise HTTPException(501, "local speech recognition not installed (pip install faster-whisper)")
    size = os.environ.get("AGROTWIN_WHISPER", "small")
    if size not in _whisper:
        _whisper[size] = WhisperModel(size, device="cpu", compute_type="int8")
    import tempfile
    data = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp:
        tmp.write(data)
        path = tmp.name
    try:
        segs, info = _whisper[size].transcribe(path, language="ar" if lang == "ar" else "en", beam_size=1, vad_filter=True)
        text = " ".join(s.text.strip() for s in segs).strip()
    finally:
        os.unlink(path)
    return dict(text=text, engine=f"faster-whisper {size} (local)")

# ---------------------------------------------------------------------------
# Unique 2: canal mode — neighbours on one canal coordinate their rotations
# ---------------------------------------------------------------------------

class CanalReq(BaseModel):
    farm_ids: list[str] | None = None      # saved farms; empty → the demo canal
    tolerance: float = 10.0

@app.post("/api/canal")
def canal_ep(req: CanalReq):
    if req.farm_ids:
        src = [f for f in _farms() if f["id"] in req.farm_ids]
        farms = [dict(id=f["id"], name=f["name"], lat=f["lat"], lon=f["lon"], existing=f["existing"],
                      area_feddan=(f.get("area_ha") or 0.42) / 0.42) for f in src]
        demo = False
    else:
        farms, demo = [dict(f) for f in unique.DEMO_CANAL], True
    out = _coordinate(farms, req.tolerance)
    out["demo"] = demo
    return out

def _coordinate(farms: list[dict], tolerance: float) -> dict:
    if len(farms) < 2:
        raise HTTPException(422, "coordination needs at least two farms")
    runs = {}
    for f in farms:
        s = site(f["lat"], f["lon"])
        meta = site_meta(s["lat"], s["lon"])
        sc = soilmod.classify(s["soil"])
        irrigated = meta.get("irrigated", True)
        plan = rp.Plan(existing=tuple(f["existing"]), irrigated=irrigated, soil_class=sc,
                       excluded=rules.for_site(s["lat"], s["lon"], sc)["exclude"])
        wx = _wx(s, 1.0, 0.0)
        runs[f["id"]] = rp.run(wx, plan, econ.load_prices(), s["soil"].get("clay", 35) or 35)
        f.update(wx=wx, soil_class=sc, irrigated=irrigated)
    out = unique.canal(farms, runs, tolerance)
    for fo in out["farms"]:
        for k in ("current", "own_best", "coordinated"):
            fo[k]["label"] = dict(en=report.label(fo[k]["seq"], "en"), ar=report.label(fo[k]["seq"], "ar"))
    return _clean(out)

# ---------------------------------------------------------------------------
# Together: neighbour groups (coordinated plans) and the seed exchange (backend/community.py, backend/store.py)
# ---------------------------------------------------------------------------

def _community_errors(fn):
    try:
        return fn()
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'"))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))

@app.get("/api/community/status")
def community_status():
    return store.status()

class GroupNew(BaseModel):
    name: str
    canal: str | None = None

@app.post("/api/groups")
def group_new(g: GroupNew):
    return community.create_group(g.name, g.canal)

@app.get("/api/groups/{code}")
def group_get(code: str):
    g = community.get_group(code)
    if not g:
        raise HTTPException(404, "no group with this code")
    return community.public_group(g)

class GroupJoin(BaseModel):
    name: str
    lat: float
    lon: float
    area_feddan: float
    existing: list[str]
    pin: str
    override_land: bool = False

@app.post("/api/groups/{code}/members")
def group_join(code: str, m: GroupJoin):
    land = land_for(m.lat, m.lon, m.lat, m.lon)
    if land.get("verdict") == "not_farmland" and not m.override_land:
        raise HTTPException(409, dict(code="not_farmland", message=land["text"]["en"], land=land))
    return _community_errors(lambda: community.join_group(code, m.name, m.lat, m.lon, m.area_feddan, m.existing, m.pin))

class PinBody(BaseModel):
    pin: str

@app.post("/api/groups/{code}/members/{mid}/leave")
def group_leave(code: str, mid: str, b: PinBody):
    return dict(ok=_community_errors(lambda: community.leave_group(code, mid, b.pin)))

class Coord(BaseModel):
    tolerance: float = 10.0

@app.post("/api/groups/{code}/coordinate")
def group_coordinate(code: str, c: Coord):
    g = community.get_group(code)
    if not g:
        raise HTTPException(404, "no group with this code")
    farms = [dict(id=m["id"], name=m["name"], lat=round(m["lat"], 3), lon=round(m["lon"], 3), existing=m["existing"],
                  area_feddan=m["area_feddan"]) for m in g["members"].values()]
    out = _coordinate(farms, max(0.0, min(c.tolerance, 25.0)))
    out["group"] = community.public_group(g)
    return out

@app.get("/api/seeds")
def seeds_search(lat: float, lon: float, crop: str | None = None, kind: str | None = None, radius_km: float = 60):
    return community.search(lat, lon, crop, kind, max(1.0, min(radius_km, 500.0)))

@app.post("/api/seeds")
def seeds_post(d: dict):
    return _community_errors(lambda: community.create_listing(d))

@app.post("/api/seeds/{rid}/delete")
def seeds_delete(rid: str, b: PinBody):
    return dict(ok=_community_errors(lambda: community.delete_listing(rid, b.pin)))

@app.get("/api/seeds/viability")
def seeds_viability(crop: str, harvested: str, storage: str = "normal", germination_pct: float | None = None):
    if crop not in CROPS:
        raise HTTPException(422, "unknown crop")
    return _community_errors(lambda: community.viability(crop, harvested, storage, germination_pct))

# ---------------------------------------------------------------------------
# Egyptian Arabic voice (Microsoft neural voices via edge-tts; cached; browser voice as fallback)
# ---------------------------------------------------------------------------

class SpeakReq(BaseModel):
    text: str
    lang: str = "ar"
    voice: str | None = None

@app.post("/api/speak")
async def speak(req: SpeakReq):
    voice = req.voice or ("ar-EG-SalmaNeural" if req.lang == "ar" else "en-US-AriaNeural")
    if voice not in ("ar-EG-SalmaNeural", "ar-EG-ShakirNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"):
        raise HTTPException(400, "unknown voice")
    text = req.text.strip()[:900]
    h = hashlib.sha1(f"{voice}|{text}".encode()).hexdigest()[:16]
    path = DATA / "audio" / f"{h}.mp3"
    if not path.exists():
        if OFFLINE:
            raise HTTPException(503, "offline and not cached")
        try:
            import edge_tts
            path.parent.mkdir(parents=True, exist_ok=True)
            await edge_tts.Communicate(text, voice, rate="-8%").save(str(path))
        except Exception as exc:
            raise HTTPException(503, f"voice service unavailable: {exc}")
    return FileResponse(path, media_type="audio/mpeg")

# ---------------------------------------------------------------------------
# Investor view: how the money moves when prices or weather move
# ---------------------------------------------------------------------------

@app.post("/api/sensitivity")
def sensitivity(req: SimRequest):
    """The same three rotations re-run under price and weather shocks (median and worst-10% profit)."""
    base = simulate(req)
    s = site(req.lat, req.lon)
    seqs = [tuple(r["seq"]) for r in base["rotations"]]
    sc, irrigated = base["site"]["soil_class"], base["site"]["irrigated"]
    plan = rp.Plan(existing=tuple(req.existing[:2]), irrigated=irrigated, soil_class=sc, price_overrides=req.price_overrides)
    prices = econ.load_prices()

    def run(rain, temp, price):
        wx = _wx(s, rain, temp)
        sim = wb.simulate(list(seqs), wx, sc, irrigated)
        eco = econ.slot_economics(sim, prices, price, rp.effective_overrides(plan))
        yr = eco["profit"].sum(2) / wb.YEARS
        water = sim["irr_gross"].sum(2) * 4.2 / wb.YEARS
        return [dict(median=float(np.median(yr[i])), p10=float(np.percentile(yr[i], 10)),
                     loss=float((yr[i] < 0).mean()), water=float(np.median(water[i]))) for i in range(len(seqs))]
    cases = [("base", req.rain_mult, req.temp_offset, req.price_mult),
             ("price_down", req.rain_mult, req.temp_offset, req.price_mult * 0.8),
             ("price_up", req.rain_mult, req.temp_offset, req.price_mult * 1.2),
             ("dry", req.rain_mult * 0.7, req.temp_offset, req.price_mult),
             ("hot", req.rain_mult, req.temp_offset + 1.5, req.price_mult),
             ("hot_dry_cheap", req.rain_mult * 0.7, req.temp_offset + 1.5, req.price_mult * 0.8)]
    out = {name: run(r, t, p) for name, r, t, p in cases}
    return _clean(dict(rotations=[dict(rotation_id=b["rotation_id"], label=b["label"]) for b in base["rotations"]],
                       cases=out, source="computed: same rotations re-run on shifted nasa:POWER weather / prices"))

# ---------------------------------------------------------------------------
# Map inspector: quick facts for any point (cache-first)
# ---------------------------------------------------------------------------

@app.get("/api/point")
def point(lat: float, lon: float):
    s = site(lat, lon)
    w = s["weather"]
    recent = w[w.index.year >= w.index[-1].year - 10]
    yrs = recent.groupby(recent.index.year)
    rain = float(yrs["PRECTOTCORR"].sum().iloc[:-1].mean())
    et0 = float(yrs["ET0"].sum().iloc[:-1].mean())
    clim = history.climate_summary(w)
    near = min(SITES.values(), key=lambda m: (m["lat"] - s["lat"]) ** 2 + (m["lon"] - s["lon"]) ** 2)
    return _clean(dict(
        lat=s["lat"], lon=s["lon"], elev=dict(value=s["elev"], unit="m", source="nasa:POWER"),
        soil_class=soilmod.classify(s["soil"]), clay=dict(value=s["soil"].get("clay"), source=s["soil"]["source"]),
        rain=dict(value=rain, unit="mm/yr (10-yr mean)", source="nasa:POWER PRECTOTCORR"),
        et0=dict(value=et0, unit="mm/yr (10-yr mean)", source="computed:FAO-56 from nasa:POWER"),
        aridity=dict(value=rain / et0 if et0 else None, source="computed:rain / ET0"),
        tmax_trend=dict(value=clim["trend_per_decade"]["tmax"], unit="°C/decade", source="computed:nasa:POWER"),
        hot_days_trend=dict(value=clim["trend_per_decade"]["hot_days"], unit="days/decade", source="computed:nasa:POWER"),
        likely_irrigated=rain < 250,
        nearest_demo=dict(id=near["id"], name=near["name"]),
        meta=site_meta(s["lat"], s["lon"]),
        land=_land_summary(land_for(s["lat"], s["lon"], lat, lon), "on"),
    ))

# ---------------------------------------------------------------------------
# My farms: saved fields, boundaries and plan history (stays on this machine)
# ---------------------------------------------------------------------------

FARMS = DATA / "farms" / "farms.json"

def _farms() -> list:
    return json.loads(FARMS.read_text()) if FARMS.exists() else []

def _save_farms(fs):
    FARMS.parent.mkdir(parents=True, exist_ok=True)
    tmp = FARMS.with_suffix(".tmp")
    tmp.write_text(json.dumps(fs, ensure_ascii=False, indent=1))
    tmp.replace(FARMS)

class Farm(BaseModel):
    id: str | None = None
    name: str
    lat: float
    lon: float
    polygon: list[list[float]] | None = None      # [[lat, lon], ...]
    area_ha: float | None = None
    existing: list[str] = Field(default_factory=lambda: ["wheat", "rice"])
    irrigated: bool = True
    notes: str = ""

@app.get("/api/farms")
def farms_list():
    return _farms()

@app.post("/api/farms")
def farms_save(f: Farm):
    fs = _farms()
    d = f.model_dump()
    if not d["id"]:
        d["id"] = "farm_" + hashlib.sha1(f"{f.name}{time.time()}".encode()).hexdigest()[:8]
        d["created"] = time.strftime("%Y-%m-%d %H:%M")
        d["plans"] = []
        fs.append(d)
    else:
        old = next((x for x in fs if x["id"] == d["id"]), None)
        if not old:
            raise HTTPException(404, "farm not found")
        d["plans"] = old.get("plans", [])
        d["created"] = old.get("created")
        fs = [d if x["id"] == d["id"] else x for x in fs]
    d["updated"] = time.strftime("%Y-%m-%d %H:%M")
    _save_farms(fs)
    return d

@app.delete("/api/farms/{fid}")
def farms_delete(fid: str):
    _save_farms([x for x in _farms() if x["id"] != fid])
    return dict(ok=True)

class PlanSnap(BaseModel):
    label: str
    rotation_id: str
    seq: list[str]
    profit: dict
    water_m3: dict
    loss_year_share: float
    scenario: dict
    weights: dict
    mode: str

@app.post("/api/farms/{fid}/plans")
def farms_plan(fid: str, p: PlanSnap):
    fs = _farms()
    farm = next((x for x in fs if x["id"] == fid), None)
    if not farm:
        raise HTTPException(404, "farm not found")
    snap = p.model_dump()
    snap["saved"] = time.strftime("%Y-%m-%d %H:%M")
    farm.setdefault("plans", []).insert(0, snap)
    farm["plans"] = farm["plans"][:20]
    _save_farms(fs)
    return farm

# ---------------------------------------------------------------------------
# Council + Field Card
# ---------------------------------------------------------------------------

class ExplainRequest(SimRequest):
    lang: str = "en"
    use_llm: bool = True

@app.post("/api/council")
def council_ep(req: ExplainRequest):
    res = simulate(SimRequest(**req.model_dump(exclude={"lang", "use_llm"})))
    return council.explain(res, req.lang, req.use_llm)

_cards: dict = {}

@app.post("/api/fieldcard")
def fieldcard_ep(req: ExplainRequest, request: Request):
    res = simulate(SimRequest(**req.model_dump(exclude={"lang", "use_llm"})))
    url = f"{str(request.base_url).rstrip('/')}/?site={res['site']['id']}&lens=farmer&lang={req.lang}"
    cid = hashlib.sha1((url + json.dumps(res["order"]) + str(time.time())).encode()).hexdigest()[:10]
    _cards[cid] = fieldcard.card_html(res, req.lang, url)
    text = fieldcard.whatsapp(res, req.lang, url)
    return dict(id=cid, print_url=f"/fieldcard/{cid}", whatsapp=text, chars=len(text), url=url)

@app.get("/fieldcard/{cid}")
def fieldcard_view(cid: str):
    if cid not in _cards:
        raise HTTPException(404, "card expired; generate it again")
    return HTMLResponse(_cards[cid])

# ---------------------------------------------------------------------------
# Scout
# ---------------------------------------------------------------------------

def _auth(authorization: str | None):
    if not TOKEN:
        raise HTTPException(503, "robot uploads are switched off here: set AGROTWIN_TOKEN on the server")
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "bad or missing bearer token")

@app.post("/api/scout/run")
def scout_run(run: dict, authorization: str | None = Header(default=None)):
    _auth(authorization)
    try:
        r = scout.store_run(run)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    _result_cache.clear()
    return r

class Calib(BaseModel):
    site_id: str
    samples: list[dict]
    soil_class: str | None = None

@app.post("/api/scout/calibrate")
def scout_calibrate(c: Calib, authorization: str | None = Header(default=None)):
    _auth(authorization)
    meta = SITES.get(c.site_id)
    sc = c.soil_class or (soilmod.classify(site(meta["lat"], meta["lon"])["soil"]) if meta else "loam")
    try:
        cal = scout.calibrate(c.site_id, c.samples, sc)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    _result_cache.clear()
    return cal

class SimRun(BaseModel):
    lat: float
    lon: float
    truth_year: int | None = None
    days: int = 135
    existing: list[str] | None = None

@app.post("/api/scout/simulate")
def scout_simulate(req: SimRun):
    s = site(req.lat, req.lon)
    meta = site_meta(s["lat"], s["lon"])
    sc = soilmod.classify(s["soil"])
    irrigated = meta.get("irrigated", True)
    if irrigated:
        raise HTTPException(422, "Simulated Scout runs are for rain-fed sites: on an irrigated field the "
                                 "model needs the farmer's irrigation dates to predict soil moisture.")
    ex = tuple((req.existing or meta.get("existing") or ["barley", FALLOW])[:2])
    wx = _wx(s, 1.0, 0.0)
    wet = wb.simulate([ex * wb.YEARS], wx, sc, False, None, keep_wetness_days=365)["wet"][0]
    years = wx["years"]
    ty = req.truth_year if req.truth_year in years else years[int(np.argmin(wet[:, :120].mean(1)))]
    scout.delete_runs(meta["id"])
    run, cal = scout.simulate_run(meta["id"], wet, years, ty, req.days, sc)
    _result_cache.clear()
    return dict(run_id=run["run_id"], truth_year=ty, days=req.days, n_points=len(run["points"]),
                mode="SIMULATED", calibration_id=cal["id"])

@app.get("/api/scout/runs")
def scout_runs(site_id: str):
    return dict(runs=scout.list_runs(site_id), calibration=scout.latest_calibration(site_id))

@app.delete("/api/scout/runs")
def scout_clear(site_id: str):
    scout.delete_runs(site_id)
    _result_cache.clear()
    return dict(ok=True)

@app.get("/api/scout/export")
def scout_export(site_id: str):
    return JSONResponse(scout.export(site_id), headers={
        "Content-Disposition": f'attachment; filename="agrotwin_{site_id}_my_farm_data.json"'})

# ---------------------------------------------------------------------------
# Robot telemetry + leaf camera (live Verdex)
# ---------------------------------------------------------------------------

@app.get("/api/robot/state")
def robot_state():
    st = robot.state()
    st["model"] = {k: v for k, v in disease._info.items() if k != "class_names"}
    return _clean(st)

@app.post("/api/robot/telemetry")
def telemetry(payload: dict, authorization: str | None = Header(default=None)):
    _auth(authorization)
    try:
        return robot.ingest(payload, source=payload.get("source", "live"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))

class Detection(BaseModel):
    label: str
    confidence: float = 0.9
    source: str = "replay"

@app.post("/api/robot/detect")
def detect(d: Detection):
    if d.label not in DISEASE_CLASSES:
        raise HTTPException(400, f"unknown class {d.label}")
    _result_cache.clear()
    return robot.detect(d.label, d.confidence, d.source)

@app.get("/api/model")
def model_info():
    return disease.load()

@app.post("/api/robot/diagnose")
async def diagnose(file: UploadFile = File(...)):
    data = await file.read()
    try:
        res = disease.classify(data)
    except RuntimeError as exc:
        raise HTTPException(503, f"disease model unavailable: {exc}")
    thumb = "data:image/jpeg;base64," + base64.b64encode(data).decode() if len(data) < 400_000 else None
    if res["known"]:
        d = robot.detect(res["label"], res["confidence"], "camera", image=thumb)
        d["known"] = True
        _result_cache.clear()
    res["recorded"] = res["known"]
    return res

@app.post("/api/robot/sim/start")
def robot_sim(req: SimRun):
    s = site(req.lat, req.lon)
    robot.start_sim(s["weather"], s["lat"], s["lon"])
    return dict(mode=robot.mode)

@app.post("/api/robot/reset")
def robot_reset():
    robot.reset()
    _result_cache.clear()
    return dict(mode=robot.mode)

# ---------------------------------------------------------------------------
# Validation wall + static demo
# ---------------------------------------------------------------------------

@app.get("/api/validation")
def validation():
    p = ROOT / "qa" / "REPORT.json"
    if not p.exists():
        return dict(status="not run", how="make validate")
    return _clean(json.loads(p.read_text()))

@app.get("/api/backtest")
def backtest_report():
    p = ROOT / "qa" / "BACKTEST.json"
    if not p.exists():
        return dict(status="not run", how="python qa/backtest.py")
    return _clean(json.loads(p.read_text()))

@app.get("/methods")
def methods_page():
    return FileResponse(FRONT / "methods.html")

@app.get("/demo/{site_id}")
def demo(site_id: str):
    p = DATA / "demo" / f"{site_id}.json"
    if not p.exists():
        raise HTTPException(404, "no precomputed demo for this site (run scripts/build_demo.py)")
    return json.loads(p.read_text())

@app.get("/api/health")
def health():
    info = disease.load()
    return dict(ok=True, offline=OFFLINE, sites=len(SITES), model=info.get("loaded"), model_runtime=info.get("runtime"),
                scout_uploads=bool(TOKEN))

FRONT = ROOT / "frontend"

@app.get("/")
def index():
    return FileResponse(FRONT / "index.html")

@app.get("/sw.js")
def service_worker():
    # served from the root so it may control the whole app (installable, works offline)
    return FileResponse(FRONT / "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/"})

@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(FRONT / "manifest.webmanifest", media_type="application/manifest+json")

app.mount("/static", StaticFiles(directory=FRONT), name="static")
