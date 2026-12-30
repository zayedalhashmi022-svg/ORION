"""
Cloud ORION's reminders/scheduled texts/calls -- same idea as the laptop's orion_remind.py,
but since this runs on a free host that can sleep, there's no in-process job queue. Instead,
every entry stores its next UTC fire time, and an external cron pings /cron (see main.py)
once a minute; that handler fires anything due and reschedules dailies.

Four kinds here (no 'autowork' -- that's laptop-only and out of scope for the cloud build):
  - message: a Telegram text to the owner.
  - sms: a real text (Twilio) to the 'to' number.
  - call: a real phone call (Twilio) to the 'to' number that speaks the text.
  - stocks: a fresh market summary (indices + today's top movers), generated live at
    fire time and sent on Telegram -- its stored 'text' is just a placeholder, unused.
"""
import uuid
from datetime import datetime, timedelta, timezone as _tz

import store

UAE = _tz(timedelta(hours=4))
KEY = "orion:reminders"
MAX_REMINDERS = 40


def _load():
    return store.get_json(KEY, [])


def _save(items):
    store.set_json(KEY, items)


def _parse_hhmm(s):
    h, m = s.strip().split(":")
    h, m = int(h), int(m)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError("time must be HH:MM, 00:00 to 23:59")
    return h, m


def _next_fire_utc(repeat, h, m, date_str, now_utc=None):
    now_utc = now_utc or datetime.now(_tz.utc)
    now_uae = now_utc.astimezone(UAE)
    if date_str:
        y, mo, d = (int(x) for x in date_str.split("-"))
        local = datetime(y, mo, d, h, m, tzinfo=UAE)
    else:
        local = now_uae.replace(hour=h, minute=m, second=0, microsecond=0)
        if local <= now_uae:
            local += timedelta(days=1)
    return local.astimezone(_tz.utc)


def add(owner_chat_id, kind, repeat, time_str, text, date_str=None, to=None):
    if kind not in ("message", "sms", "call", "stocks"):
        raise ValueError("kind must be 'message', 'sms', 'call' or 'stocks'")
    if repeat not in ("daily", "once"):
        raise ValueError("repeat must be 'daily' or 'once'")
    text = (text or "").strip()
    if not text:
        raise ValueError("Need some text to say.")
    to = (to or "").strip() or None
    if kind in ("sms", "call") and not to:
        raise ValueError("Need a phone number to send that to.")
    items = _load()
    if len(items) >= MAX_REMINDERS:
        raise ValueError(f"You've already got {MAX_REMINDERS} reminders saved \u2014 remove one first.")
    h, m = _parse_hhmm(time_str)
    next_fire = _next_fire_utc(repeat, h, m, date_str)
    entry = {"id": uuid.uuid4().hex[:10], "kind": kind, "repeat": repeat,
             "time": f"{h:02d}:{m:02d}", "date": date_str or None, "text": text,
             "owner_chat_id": owner_chat_id, "to": to, "next_fire": next_fire.isoformat()}
    items.append(entry)
    _save(items)
    return entry


def list_all():
    return _load()


def remove(rid):
    items = _load()
    kept = [i for i in items if i["id"] != rid]
    _save(kept)
    return len(kept) != len(items)


def due(now_utc=None):
    """Entries whose next_fire has passed. Doesn't remove/reschedule -- call mark_fired()
    after actually sending, so a crash mid-send doesn't silently lose the reminder."""
    now_utc = now_utc or datetime.now(_tz.utc)
    return [e for e in _load() if datetime.fromisoformat(e["next_fire"]) <= now_utc]


def mark_fired(entry):
    """Call after a due entry has actually been sent: removes a one-off, reschedules a daily
    exactly 24h after its previous fire (not "now"), so a late cron tick can't cause drift."""
    items = _load()
    for i, e in enumerate(items):
        if e["id"] == entry["id"]:
            if e["repeat"] == "once":
                items.pop(i)
            else:
                old = datetime.fromisoformat(e["next_fire"])
                items[i]["next_fire"] = (old + timedelta(days=1)).isoformat()
            break
    _save(items)
