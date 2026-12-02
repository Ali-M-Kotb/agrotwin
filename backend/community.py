"""What farmers do together: neighbour groups that coordinate their plans, and a seed exchange.

Neighbour groups (the coordination idea)
    Farms on one canal or in one village join a group with a 6-digit code. AgroTwin then plans them together so they do
    not hurt each other: (1) water — summer sowing is staggered and rotations chosen so the canal's busiest week is lower;
    (2) market — no perishable crop takes more than `market_cap` of the group's area in one season, because when every
    neighbour plants the same vegetable its price collapses (onion fell 53 % in 2026, Al Mal News). Nobody is asked to
    take a plan scoring more than `tolerance` points below their own best (unique.canal).

Seed exchange
    A farmer posts seed they have but will not sow in time (or seed they need). AgroTwin works out whether the seed will
    still germinate by that crop's next sowing date, using typical storage life, and flags seed that will not keep until
    its season so it is swapped now instead of wasted. Listings near each other are matched, including two-way swaps.

Privacy: locations are stored to ~1 km for the seed exchange; a phone number is shown only if the farmer ticked
consent; each post and each group membership is protected by a PIN (stored hashed).
"""
from __future__ import annotations

import hashlib
import math
import re
import secrets
import time
from datetime import date, timedelta

import store
from crops import CROPS, ar_name

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _pin_hash(rid: str, pin: str) -> str:
    return hashlib.sha256(f"agrotwin|{rid}|{pin}".encode()).hexdigest()


def _check_pin(pin: str) -> str:
    pin = (pin or "").strip()
    if not re.fullmatch(r"\d{4,8}", pin):
        raise ValueError("PIN must be 4 to 8 digits")
    return pin


def _clean_text(s, n):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = 0.5 - math.cos((lat2 - lat1) * p) / 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2
    return 12742 * math.asin(math.sqrt(a))


# ---------------------------------------------------------------------------
# neighbour groups
# ---------------------------------------------------------------------------

MAX_MEMBERS = 40


def create_group(name: str, canal: str | None = None) -> dict:
    name = _clean_text(name, 60) or "Our canal"
    for _ in range(20):
        code = f"{secrets.randbelow(900000) + 100000}"
        if not store.get("groups", code):
            break
    g = dict(code=code, name=name, canal=_clean_text(canal, 60) or None, created=time.strftime("%Y-%m-%d"), members={})
    store.put("groups", code, g)
    return public_group(g)


def public_group(g: dict) -> dict:
    return dict(code=g["code"], name=g["name"], canal=g.get("canal"), created=g.get("created"),
                members=[{k: v for k, v in m.items() if k not in ("pin_hash", "lat", "lon")} | dict(lat=round(m["lat"], 2), lon=round(m["lon"], 2))
                         for m in g["members"].values()],
                total_feddan=round(sum(m["area_feddan"] for m in g["members"].values()), 2))


def get_group(code: str) -> dict | None:
    return store.get("groups", re.sub(r"\D", "", code or ""))


def join_group(code: str, name: str, lat: float, lon: float, area_feddan: float, existing: list[str], pin: str) -> dict:
    g = get_group(code)
    if not g:
        raise KeyError("no group with this code")
    if len(g["members"]) >= MAX_MEMBERS:
        raise ValueError(f"a group holds at most {MAX_MEMBERS} farms")
    pin = _check_pin(pin)
    w, s = (existing + ["fallow", "fallow"])[:2]
    if w != "fallow" and (w not in CROPS or CROPS[w]["season"] != "winter"):
        raise ValueError(f"unknown winter crop {w}")
    if s != "fallow" and (s not in CROPS or CROPS[s]["season"] != "summer"):
        raise ValueError(f"unknown summer crop {s}")
    area = float(area_feddan)
    if not 0.05 <= area <= 500:
        raise ValueError("area must be between 0.05 and 500 feddans")
    mid = secrets.token_hex(4)
    g["members"][mid] = dict(id=mid, name=_clean_text(name, 40) or "Farm", lat=round(float(lat), 4), lon=round(float(lon), 4),
                             area_feddan=round(area, 2), existing=[w, s], joined=time.strftime("%Y-%m-%d"), pin_hash=_pin_hash(mid, pin))
    store.put("groups", g["code"], g)
    return dict(member_id=mid, group=public_group(g))


def leave_group(code: str, mid: str, pin: str) -> bool:
    g = get_group(code)
    if not g or mid not in g["members"]:
        raise KeyError("not found")
    if g["members"][mid]["pin_hash"] != _pin_hash(mid, _check_pin(pin)):
        raise PermissionError("wrong PIN")
    del g["members"][mid]
    store.put("groups", g["code"], g)
    return True


# ---------------------------------------------------------------------------
# seed exchange
# ---------------------------------------------------------------------------

# Typical storage life in ordinary (dry, shaded) storage, years. Vegetables: extension seed-viability tables
# (Iowa State IPM 'Vegetable seed life'; Purdue 'Storing leftover garden seed'): onion 1, pepper 2, carrot 3, tomato 4.
# Field crops: assumption:seed_life_field_crops (typical farm storage), to be confirmed with the national seed authority.
SEED_LIFE = {"onion": 1, "pepper": 2, "carrot": 3, "tomato": 4,
             "wheat": 2, "barley": 2, "rice": 2, "maize": 2, "sorghum": 2, "faba": 2, "lentil": 2, "soybean": 1, "groundnut": 1,
             "sunflower": 1, "flax": 2, "berseem": 3, "cotton": 2, "sugarbeet": 2, "potato": 0.5}
SEED_LIFE_SOURCE = {c: ("quoted:https://www.ipm.iastate.edu/ipm/hortnews/1999/4-2-1999/veggielife.html" if c in ("onion", "pepper", "carrot", "tomato")
                        else "assumption:seed_life_field_crops") for c in SEED_LIFE}
STORAGE_FACTOR = {"cool_dry": 1.5, "normal": 1.0, "hot_humid": 0.5}     # assumption:seed_storage_factor (heat and damp age seed fast)


def next_sowing(crop: str, today: date | None = None) -> date:
    today = today or date.today()
    m, d = CROPS[crop]["sow"]
    cand = date(today.year, m, d)
    return cand if cand >= today - timedelta(days=14) else date(today.year + 1, m, d)


def viability(crop: str, harvested: str, storage: str = "normal", germination_pct: float | None = None, today: date | None = None) -> dict:
    """harvested: 'YYYY-MM'. Status for the farmer: keeps / good_for_next / swap_now / test_first."""
    today = today or date.today()
    y, mo = (int(x) for x in harvested.split("-")[:2])
    made = date(y, mo, 15)
    life_y = SEED_LIFE.get(crop, 2) * STORAGE_FACTOR.get(storage, 1.0)
    good_until = made + timedelta(days=round(365 * life_y))
    sow = next_sowing(crop, today)
    if germination_pct is not None and germination_pct < 70:
        status = "test_first"
    elif good_until < today:
        status = "test_first"
    elif good_until >= sow + timedelta(days=365):
        status = "keeps"
    elif good_until >= sow:
        status = "good_for_next"
    else:
        status = "swap_now"
    return dict(status=status, good_until=str(good_until), next_sowing=str(sow), life_years=round(life_y, 1),
                days_to_sowing=(sow - today).days, source=SEED_LIFE_SOURCE.get(crop, "assumption:seed_life_field_crops"),
                storage_source="assumption:seed_storage_factor")


def create_listing(d: dict) -> dict:
    kind = d.get("kind")
    if kind not in ("offer", "want"):
        raise ValueError("kind must be offer or want")
    crop = d.get("crop")
    if crop not in CROPS:
        raise ValueError(f"unknown crop {crop}")
    pin = _check_pin(d.get("pin"))
    qty = float(d.get("qty_kg") or 0)
    if not 0 < qty <= 100000:
        raise ValueError("quantity must be between 0 and 100,000 kg")
    harvested = d.get("harvested")
    if kind == "offer":
        if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(harvested or "")):
            raise ValueError("harvested must be YYYY-MM")
        if date(int(harvested[:4]), int(harvested[5:7]), 1) > date.today():
            raise ValueError("harvest month is in the future")
    phone = re.sub(r"\D", "", str(d.get("whatsapp") or ""))
    if phone and not d.get("consent_contact"):
        raise ValueError("tick the box to show your WhatsApp number, or leave it empty")
    if phone and not 9 <= len(phone) <= 15:
        raise ValueError("WhatsApp number looks wrong (country code + number)")
    import rules
    lat, lon = float(d["lat"]), float(d["lon"])
    gov = rules.governorate(lat, lon)
    rid = secrets.token_hex(5)
    rec = dict(id=rid, kind=kind, crop=crop, variety=_clean_text(d.get("variety"), 40), qty_kg=round(qty, 1),
               harvested=harvested if kind == "offer" else None, storage=d.get("storage") if d.get("storage") in STORAGE_FACTOR else "normal",
               germination_pct=(float(d["germination_pct"]) if d.get("germination_pct") not in (None, "") else None),
               wants=[c for c in (d.get("wants") or []) if c in CROPS][:5], terms=d.get("terms") if d.get("terms") in ("swap", "free", "sell") else "swap",
               nickname=_clean_text(d.get("nickname"), 30) or "Farmer", whatsapp=phone or None, note=_clean_text(d.get("note"), 200),
               lat=round(lat, 2), lon=round(lon, 2), governorate=(gov or {}).get("name"), governorate_ar=(gov or {}).get("name_ar"),
               created=time.strftime("%Y-%m-%d"), expires=str(date.today() + timedelta(days=120)), pin_hash=_pin_hash(rid, pin))
    store.put("seeds", rid, rec)
    return public_listing(rec)


def public_listing(r: dict, lat: float | None = None, lon: float | None = None) -> dict:
    out = {k: v for k, v in r.items() if k != "pin_hash"}
    out["crop_name"] = dict(en=CROPS[r["crop"]]["name"], ar=ar_name(r["crop"]))
    if r["kind"] == "offer" and r.get("harvested"):
        out["viability"] = viability(r["crop"], r["harvested"], r.get("storage", "normal"), r.get("germination_pct"))
    else:
        out["needed_by"] = str(next_sowing(r["crop"]))
    if lat is not None:
        out["distance_km"] = round(km(lat, lon, r["lat"], r["lon"]), 1)
    if r.get("whatsapp"):
        out["whatsapp_link"] = f"https://wa.me/{r['whatsapp']}"
    return out


def delete_listing(rid: str, pin: str) -> bool:
    r = store.get("seeds", rid)
    if not r:
        raise KeyError("not found")
    if r["pin_hash"] != _pin_hash(rid, _check_pin(pin)):
        raise PermissionError("wrong PIN")
    return store.delete("seeds", rid)


URGENCY = {"swap_now": 0, "good_for_next": 1, "test_first": 2, "keeps": 3}


def search(lat: float, lon: float, crop: str | None = None, kind: str | None = None, radius_km: float = 60) -> dict:
    today = str(date.today())
    live = [r for r in store.all("seeds") if r.get("expires", today) >= today]
    items = [public_listing(r, lat, lon) for r in live]
    items = [x for x in items if x["distance_km"] <= radius_km and (not crop or x["crop"] == crop) and (not kind or x["kind"] == kind)]
    items.sort(key=lambda x: (URGENCY.get((x.get("viability") or {}).get("status"), 1), x["distance_km"]))
    # matches: an offer of crop c near a want of crop c; two-way swaps when each side wants what the other offers
    offers = [x for x in items if x["kind"] == "offer"]
    wants = [x for x in items if x["kind"] == "want"]
    matches = []
    for o in offers:
        for w in wants:
            if w["crop"] == o["crop"] and w["id"] != o["id"]:
                matches.append(dict(type="offer_want", offer=o["id"], want=w["id"], crop=o["crop"],
                                    km=round(km(o["lat"], o["lon"], w["lat"], w["lon"]), 1)))
        for o2 in offers:
            if o2["id"] < o["id"] and o["crop"] in o2.get("wants", []) and o2["crop"] in o.get("wants", []):
                matches.append(dict(type="two_way_swap", a=o["id"], b=o2["id"], crops=[o["crop"], o2["crop"]],
                                    km=round(km(o["lat"], o["lon"], o2["lat"], o2["lon"]), 1)))
    matches.sort(key=lambda m: m["km"])
    return dict(listings=items, matches=matches[:30], radius_km=radius_km,
                note="Seed life is typical, not guaranteed: test germination (10 seeds on a wet cloth) before you rely on old seed.")
