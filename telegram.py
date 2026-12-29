"""
A minimal Telegram Bot API client, HTTP-only (no python-telegram-bot dependency) --
this cloud service runs in webhook mode, so it only ever needs to send messages and
parse the JSON Telegram posts to /telegram, never to long-poll.

IMPORTANT: a Telegram bot token can only be in ONE mode at a time -- webhook OR polling,
not both. If the laptop's orion_bot.py is still polling with the SAME bot token, setting
a webhook here will make the laptop's polling start failing (and vice versa). Either use
a second, separate bot token for this cloud service, or fully switch the one bot to
webhook mode and stop polling it from the laptop.
"""
import json
import os
import urllib.request

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
OWNER_CHAT_ID = os.getenv("OWNER_CHAT_ID", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}"


def ready():
    return bool(TOKEN)


def send(chat_id, text):
    if not ready():
        return False
    data = json.dumps({"chat_id": chat_id, "text": text[:4000]}).encode()
    req = urllib.request.Request(API + "/sendMessage", data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception:
        return False


def send_owner(text):
    if not OWNER_CHAT_ID:
        return False
    return send(OWNER_CHAT_ID, text)


def set_webhook(url):
    """Call once (see set_webhook.py) to point Telegram at this server."""
    data = json.dumps({"url": url}).encode()
    req = urllib.request.Request(API + "/setWebhook", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())
