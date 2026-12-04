"""Shared storage for what farmers post for each other (neighbour groups, the seed exchange).

On the cloud deployment every visitor must see the same data, and Vercel's /tmp is wiped between server instances.
So when Upstash Redis is connected (Vercel → Storage / Marketplace → Upstash, which sets KV_REST_API_URL and
KV_REST_API_TOKEN, or UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN), records live there, reached over HTTPS with
`requests` (no extra package). Without it (the laptop, the tests) records are JSON files under data/shared/.

Collections are hashes: put(collection, id, record), get, all, delete. Records are small JSON objects.
"""
from __future__ import annotations

import json
import os
import threading

import requests

from paths import DATA

LOCAL = DATA / "shared"
_lock = threading.Lock()


def _redis():
    url = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
    tok = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if not (url and tok):
        # Vercel lets the person connecting the store pick a prefix (e.g. STORAGE_KV_REST_API_URL): accept any prefix,
        # pairing <prefix>REST_API_URL with <prefix>REST_API_TOKEN (never the read-only token).
        for k, v in os.environ.items():
            if k.endswith("REST_API_URL") and v.startswith("https://"):
                t = os.environ.get(k[: -len("URL")] + "TOKEN")
                if t:
                    url, tok = v, t
                    break
            elif k.endswith("REDIS_REST_URL") and v.startswith("https://"):
                t = os.environ.get(k[: -len("URL")] + "TOKEN")
                if t:
                    url, tok = v, t
                    break
    return (url.rstrip("/"), tok) if url and tok else None


def _cmd(*args):
    url, tok = _redis()
    r = requests.post(url, json=[str(a) for a in args], headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    r.raise_for_status()
    body = r.json()
    if "error" in body:
        raise RuntimeError(body["error"])
    return body.get("result")


def status() -> dict:
    if _redis():
        try:
            _cmd("PING")
            return dict(backend="upstash", shared=True)
        except Exception as exc:  # noqa: BLE001
            return dict(backend="upstash", shared=False, error=str(exc)[:160])
    return dict(backend="local files", shared=not os.environ.get("VERCEL"),
            note=None if not os.environ.get("VERCEL") else "not shared between server instances: connect Upstash Redis in Vercel")


def _file(collection: str):
    return LOCAL / f"{collection}.json"


def _load(collection: str) -> dict:
    f = _file(collection)
    return json.loads(f.read_text()) if f.exists() else {}


def _save(collection: str, d: dict) -> None:
    LOCAL.mkdir(parents=True, exist_ok=True)
    tmp = _file(collection).with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    tmp.replace(_file(collection))


def put(collection: str, rid: str, rec: dict) -> dict:
    if _redis():
        _cmd("HSET", f"agrotwin:{collection}", rid, json.dumps(rec, ensure_ascii=False))
        return rec
    with _lock:
        d = _load(collection)
        d[rid] = rec
        _save(collection, d)
    return rec


def get(collection: str, rid: str) -> dict | None:
    if _redis():
        v = _cmd("HGET", f"agrotwin:{collection}", rid)
        return json.loads(v) if v else None
    return _load(collection).get(rid)


def all(collection: str) -> list[dict]:  # noqa: A001 — mirrors the store's vocabulary
    if _redis():
        flat = _cmd("HGETALL", f"agrotwin:{collection}") or []
        return [json.loads(flat[i + 1]) for i in range(0, len(flat), 2)]
    return list(_load(collection).values())


def delete(collection: str, rid: str) -> bool:
    if _redis():
        return bool(_cmd("HDEL", f"agrotwin:{collection}", rid))
    with _lock:
        d = _load(collection)
        gone = d.pop(rid, None) is not None
        _save(collection, d)
    return gone
