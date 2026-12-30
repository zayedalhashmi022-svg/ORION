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
  GET  /health         -- just returns "ok"
"""
import asyncio
import base64
import logging
import os

from aiohttp import web

import brain
import groq_stt
import phone
import remind
import telegram
import tts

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
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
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


def main():
    app = web.Application()
    app.add_routes([
        web.get("/health", health),
        web.post("/telegram", telegram_webhook),
        web.post("/voice", phone.voice),
        web.post("/turn", phone.turn),
        web.post("/wait", phone.wait),
        web.get("/cron", cron),
        web.post("/cron", cron),
        web.post("/glasses/voice", glasses_voice),
        web.options("/glasses/voice", glasses_voice_options),
        web.post("/glasses/command", glasses_command),
        web.options("/glasses/command", glasses_voice_options),
    ])
    log.info("orion-cloud starting on port %s", PORT)
    web.run_app(app, port=PORT)


if __name__ == "__main__":
    main()
