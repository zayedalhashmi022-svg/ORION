"""
Tiny REST client for Upstash Redis (https://upstash.com). Used to persist reminders,
contacts and conversation state across Render's free-tier restarts, since its own disk
does not reliably survive them.

Needs two env vars: UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN (from the
Upstash console, after creating a free Redis database).
"""
import json
import os
import urllib.parse
import urllib.request

BASE = os.getenv("UPSTASH_REDIS_REST_URL", "").rstrip("/")
TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")


def ready():
    return bool(BASE and TOKEN)


def _call(*parts):
    """Run one Upstash REST command, e.g. _call('GET', 'reminders')."""
    if not ready():
        raise RuntimeError("Upstash Redis is not configured (UPSTASH_REDIS_REST_URL/TOKEN missing).")
    url = BASE + "/" + "/".join(urllib.parse.quote(str(p), safe="") for p in parts)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())["result"]


def get_json(key, default):
    raw = _call("GET", key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def set_json(key, value):
    _call("SET", key, json.dumps(value, ensure_ascii=False))
