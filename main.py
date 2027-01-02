"""
Cloud ORION -- the always-on counterpart to the laptop's orion_bot.py/orion_app.py, for
chatting, reminders, and scheduled/real texts and calls, independent of whether the
laptop is on. Deployed on Render's free web service tier.

Routes:
  POST /telegram       -- Telegram's webhook (set once via set_webhook.py)
  POST /voice,/turn,/wait -- Twilio's voice webhook (point your Twilio number's Voice
                             config at <this service's URL>/voice)
  GET|POST /cron       -- pinged every minute by a free external cron (e.g. cron-job.org)
                          to fire due reminders and keep this instance responsive
  POST /glasses/voice  -- the Even Realities G2 plugin: WAV audio in, a transcribed-
                          and-answered reply out (CORS-enabled for the glasses WebView)
  POST /glasses/command -- quick glasses shortcuts (menu taps): {"cmd": "stocks"|
                          "reminders"} in, a plain-text reply out, no AI/voice involved
  POST /photoshop/edit  -- the laptop app's edit_photo tool: a photo + instructions in,
                          the edited photo out (via Pollinations' free image editor)
  GET  /photoshop/img/{id} -- briefly hosts a photo at a public URL so Pollinations can
                          fetch it (it edits by URL, not by upload); self-cleaning
  POST /comic/write, /comic/draw -- the G2 comics app: an idea or photos in, a script out;
                          then one drawn panel per call
  GET  /health         -- just returns "ok"
"""
import asyncio
import base64
import logging
import os
import time
import uuid

from aiohttp import web

import brain
import comic
import groq_stt
import g2_features
import phone
import photoshop
import remind
import telegram
import tts

# how long a photo sits at its temporary public URL before it's purged, win or lose
PHOTOSHOP_TTL = 600
PUBLIC_BASE = os.getenv("PUBLIC_BASE_URL", "https://orion-j9u6.onrender.com")
_temp_images = {}  # id -> (bytes, expiry timestamp)

# Must match the G2 plugin's app.json network whitelist entry exactly.
GLASSES_ORIGIN = os.getenv("GLASSES_ORIGIN", "*")

# Short replies come back as a spoken voice note; longer ones stay as text (a long
# voice note is annoying to sit through, and TTS cost/latency both grow with length).
TTS_VOICE_NOTE_MAX_CHARS = int(os.getenv("TTS_VOICE_NOTE_MAX_CHARS", "300"))


async def reply_to_telegram(chat_id, reply):
    """Speaks short replies as a voice note, falls back to text for long replies or
    if speech synthesis fails for any reason."""
    if tts.ready() and 0 < len(reply) <= TTS_VOICE_NOTE_MAX_CHARS:
        try:
            audio = await tts.synthesize(reply)
            if telegram.send_audio(chat_id, audio):
                return
        except Exception:
            log.exception("TTS failed, falling back to text")
    telegram.send(chat_id, reply)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("orion.cloud")

PORT = int(os.getenv("PORT", "10000"))


async def health(request):
    return web.Response(text="ok")


async def telegram_webhook(request):
    try:
        update = await request.json()
    except Exception:
        return web.Response(text="ok")  # Telegram only cares about the 200, not the body
    msg = update.get("message") or update.get("edited_message") or {}
    chat_id = str((msg.get("chat") or {}).get("id", ""))
    text = (msg.get("text") or "").strip()
    if not text or not chat_id:
        return web.Response(text="ok")
    if telegram.OWNER_CHAT_ID and chat_id != telegram.OWNER_CHAT_ID:
        telegram.send(chat_id, "This assistant is private.")
        return web.Response(text="ok")
    if text == "/reminders":
        items = remind.list_all()
        if not items:
            telegram.send(chat_id, "No reminders set.")
        else:
            lines = ["Your reminders:"]
            for it in items:
                when = ("every day" if it["repeat"] == "daily"
                        else (f"on {it['date']}" if it.get("date") else "once"))
                to = f" to {it['to']}" if it.get("to") else ""
                lines.append(f"\u2022 [{it['id']}] {it['kind']}{to}, {when} at {it['time']}: {it['text']}")
            lines.append("\nRemove one with /unremind <id>")
            telegram.send(chat_id, "\n".join(lines))
        return web.Response(text="ok")
    if text.startswith("/unremind"):
        rid = text.split(maxsplit=1)[1].strip() if " " in text else ""
        ok = remind.remove(rid) if rid else False
        telegram.send(chat_id, "Removed." if ok else "Usage: /unremind <id> -- see ids with /reminders")
        return web.Response(text="ok")
    reply = await brain.chat(text)
    await reply_to_telegram(chat_id, reply)
    return web.Response(text="ok")


async def cron(request):
    """Pinged every minute by an external free cron service. Fires anything due."""
    import twilio_actions as ta
    fired = 0
    for entry in remind.due():
        try:
            if entry["kind"] == "message":
                telegram.send(entry.get("owner_chat_id") or telegram.OWNER_CHAT_ID,
                              "\u23f0 " + (entry.get("text") or "Reminder!"))
            elif entry["kind"] == "sms":
                ta.send_sms(entry.get("text") or "", entry.get("to") or "")
            elif entry["kind"] == "call":
                ta.place_call(entry.get("text") or "", entry.get("to") or "")
            elif entry["kind"] == "stocks":
                import stocks
                telegram.send(entry.get("owner_chat_id") or telegram.OWNER_CHAT_ID, stocks.market_summary())
            remind.mark_fired(entry)
            fired += 1
        except Exception:
            log.exception("Reminder %s failed to fire", entry.get("id"))
    return web.Response(text=f"ok ({fired} fired)")


async def glasses_voice(request):
    """The G2 plugin POSTs {"audio_base64": "<wav file, base64>"}; we transcribe (Groq
    Whisper) and answer with the same AI brain as Telegram/phone. G2 has no speaker, so
    the reply is always plain text for the display, never audio."""
    if os.getenv("G2_ACCESS_TOKEN") and not g2_features.authorized(request, "G2_ACCESS_TOKEN"):
        return _cors_json({"error": "Pair ORION G2 in its phone settings."})
    try:
        body = await request.json()
        wav_bytes = base64.b64decode(body.get("audio_base64", ""))
        if not wav_bytes:
            return _cors_json({"error": "No audio received."})
        text = await groq_stt.transcribe(wav_bytes)
        if not text:
            return _cors_json({"error": "Didn't catch anything."})
        reply = await brain.chat(text)
        return _cors_json({"reply": reply})
    except Exception as e:
        log.exception("glasses_voice failed")
        return _cors_json({"error": f"Something went wrong: {e}"})


def _cors_json(payload):
    resp = web.json_response(payload)
    resp.headers["Access-Control-Allow-Origin"] = GLASSES_ORIGIN
    return resp


async def glasses_voice_options(request):
    """CORS preflight for the glasses app's fetch() (JSON body -> triggers OPTIONS)."""
    resp = web.Response()
    resp.headers["Access-Control-Allow-Origin"] = GLASSES_ORIGIN
    resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    return resp


def _reminders_text():
    items = remind.list_all()
    if not items:
        return "No reminders set."
    lines = ["Reminders:"]
    for it in items:
        when = "daily" if it["repeat"] == "daily" else (it.get("date") or "once")
        lines.append(f"- {it['kind']} {when} {it['time']}: {it['text']}")
    return "\n".join(lines)


async def glasses_command(request):
    """Quick glasses shortcuts (menu taps / double-tap) that skip the AI brain and
    voice entirely, since we already know exactly what's being asked."""
    if os.getenv("G2_ACCESS_TOKEN") and not g2_features.authorized(request, "G2_ACCESS_TOKEN"):
        return _cors_json({"error": "Pair ORION G2 in its phone settings."})
    try:
        body = await request.json()
        cmd = str(body.get("cmd", "")).strip()
        if cmd == "stocks":
            import stocks
            reply = await asyncio.to_thread(stocks.market_summary)
        elif cmd == "reminders":
            reply = _reminders_text()
        elif cmd == "weather":
            import weather
            lat, lon = body.get("lat"), body.get("lon")
            if lat is None or lon is None:
                return _cors_json({"error": "No location given."})
            reply = await asyncio.to_thread(weather.describe, lat, lon)
        else:
            return _cors_json({"error": f"Unknown command: {cmd}"})
        return _cors_json({"reply": reply})
    except Exception as e:
        log.exception("glasses_command failed")
        return _cors_json({"error": f"Something went wrong: {e}"})


async def comic_write(request):
    try:
        body = await request.json()
        idea = str(body.get("idea") or "")
        if body.get("audio_base64"):
            idea = await groq_stt.transcribe(base64.b64decode(body["audio_base64"]))
            if not idea:
                return _cors_json({"error": "Didn't catch that. Hold and say it again."})
        return _cors_json(await comic.write(idea, body.get("mood") or "Funny", body.get("photos") or [],
                                           body.get("style") or ""))
    except RuntimeError as e:
        return _cors_json({"error": str(e)})
    except Exception:
        log.exception("comic_write failed")
        return _cors_json({"error": "ORION couldn't write that one. Try again."})


async def comic_draw(request):
    try:
        body = await request.json()
        return _cors_json({"image_base64": await comic.draw(body.get("draw"), body.get("seed"))})
    except RuntimeError as e:
        return _cors_json({"error": str(e)})
    except Exception:
        log.exception("comic_draw failed")
        return _cors_json({"error": "That panel couldn't be drawn."})


def _purge_temp_images():
    now = time.time()
    for k in [k for k, (_, exp) in _temp_images.items() if exp < now]:
        _temp_images.pop(k, None)


async def photoshop_img(request):
    """Serves a photo that was just POSTed to /photoshop/edit, so Pollinations' editor (which fetches
    the input by URL, not by upload) can reach it. Not meant to be browsed -- just fetched once or twice
    within a few minutes, then it's gone."""
    _purge_temp_images()
    img_id = request.match_info.get("id", "").split(".")[0]
    entry = _temp_images.get(img_id)
    if not entry:
        return web.Response(status=404, text="not found or expired")
    data, _ = entry
    return web.Response(body=data, content_type="image/jpeg")


async def photoshop_edit(request):
    """The laptop app's edit_photo tool POSTs {"image_base64", "prompt"}; we host the photo briefly at a
    public URL, ask Pollinations' free "kontext" model to apply the edit, and return the result."""
    _purge_temp_images()
    img_id = None
    try:
        body = await request.json()
        raw = base64.b64decode(body.get("image_base64", "") or "")
        prompt = str(body.get("prompt", "")).strip()
        if not raw or not prompt:
            return _cors_json({"error": "Missing photo or instructions."})
        img_id = uuid.uuid4().hex
        _temp_images[img_id] = (raw, time.time() + PHOTOSHOP_TTL)
        image_url = f"{PUBLIC_BASE}/photoshop/img/{img_id}.jpg"
        edited = await photoshop.edit(image_url, prompt)
        return _cors_json({"image_base64": base64.b64encode(edited).decode()})
    except Exception as e:
        log.exception("photoshop_edit failed")
        return _cors_json({"error": f"Something went wrong: {e}"})
    finally:
        if img_id:
            _temp_images.pop(img_id, None)


def main():
    app = web.Application(client_max_size=12 * 1024 * 1024)  # photos arrive as base64; the default is 1 MB
    app.add_routes([
        web.get("/health", health),
        web.post("/telegram", telegram_webhook),
        web.post("/voice", phone.voice),
        web.post("/turn", phone.turn),
        web.post("/wait", phone.wait),
        web.get("/cron", cron),
        web.post("/cron", cron),
        web.post("/glasses/v2", g2_features.glasses),
        web.options("/glasses/v2", g2_features.options),
        web.post("/g2/agent/poll", g2_features.agent_poll),
        web.post("/g2/agent/result", g2_features.agent_result),
        web.post("/glasses/voice", glasses_voice),
        web.options("/glasses/voice", glasses_voice_options),
        web.post("/glasses/command", glasses_command),
        web.options("/glasses/command", glasses_voice_options),
        web.post("/comic/write", comic_write),
        web.options("/comic/write", glasses_voice_options),
        web.post("/comic/draw", comic_draw),
        web.options("/comic/draw", glasses_voice_options),
        web.post("/photoshop/edit", photoshop_edit),
        web.options("/photoshop/edit", glasses_voice_options),
        web.get("/photoshop/img/{id}", photoshop_img),
    ])
    log.info("orion-cloud starting on port %s", PORT)
    web.run_app(app, port=PORT)


if __name__ == "__main__":
    main()
