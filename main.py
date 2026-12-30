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
  GET  /health         -- just returns "ok"
"""
import logging
import os

from aiohttp import web

import brain
import phone
import remind
import telegram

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
    telegram.send(chat_id, reply)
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
    ])
    log.info("orion-cloud starting on port %s", PORT)
    web.run_app(app, port=PORT)


if __name__ == "__main__":
    main()
