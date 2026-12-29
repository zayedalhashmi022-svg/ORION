"""
Cloud ORION's phone line: inbound Twilio voice webhooks. No tunnel needed here --
Render's own https URL is stable, so your Twilio number just points straight at it
(see README.md for the one-time Twilio console step). Owner-only for now: a stranger
calling is rejected rather than screened (the laptop's orion_phone.py still does that
screening when it's running).
"""
import asyncio
import logging
import re
from xml.sax.saxutils import escape as xe

from aiohttp import web
from twilio.request_validator import RequestValidator

import brain
import twilio_actions as ta

log = logging.getLogger("orion.phone")
calls = {}


def twiml(*parts):
    body = '<?xml version="1.0" encoding="UTF-8"?><Response>' + "".join(parts) + "</Response>"
    return web.Response(text=body, content_type="text/xml")


def say(text):
    return f'<Say voice="{ta.CALL_VOICE}">{xe(text)}</Say>'


def gather(prompt=""):
    return ('<Gather input="speech" action="/turn" method="POST" speechTimeout="auto" '
            'speechModel="phone_call" enhanced="true" language="en-US" actionOnEmptyResult="true">'
            + (say(prompt) if prompt else "") + "</Gather>")


def digits(n):
    return re.sub(r"\D", "", n or "")


async def check(request):
    """Return the call's parameters if Twilio really signed it, else None."""
    params = dict(await request.post())
    if not ta.PUBLIC_URL:
        log.warning("PUBLIC_URL isn't set -- can't verify Twilio's signature, rejecting")
        return None
    url = ta.PUBLIC_URL + request.raw_path
    validator = RequestValidator(ta.TWILIO_TOKEN)
    if not validator.validate(url, params, request.headers.get("X-Twilio-Signature", "")):
        log.warning("Rejected unsigned phone request to %s", request.raw_path)
        return None
    return params


def is_owner(p):
    inbound = p.get("Direction", "").startswith("inbound")
    other = p.get("From") if inbound else p.get("To")
    return digits(other) == digits(ta.MY_PHONE)


async def voice(request):
    p = await check(request)
    if p is None:
        return twiml("<Reject/>")
    if not is_owner(p):
        log.warning("Rejected a non-owner call")
        return twiml("<Reject/>")
    calls[p.get("CallSid", "")] = {"task": None, "waits": 0, "silence": 0}
    msg = request.query.get("msg", "").strip()
    prompt = f"This is {ta.NAME}. {msg} Anything else?" if msg else f"Hi, it's {ta.NAME}. How can I help?"
    log.info("Call started (%s)", p.get("Direction"))
    return twiml(gather(prompt))


async def turn(request):
    p = await check(request)
    if p is None:
        return twiml("<Hangup/>")
    sid = p.get("CallSid", "")
    c = calls.setdefault(sid, {"task": None, "waits": 0, "silence": 0})
    text = (p.get("SpeechResult") or "").strip()
    if not text:
        c["silence"] += 1
        if c["silence"] >= 3:
            calls.pop(sid, None)
            return twiml(say("I'll let you go. Goodbye."), "<Hangup/>")
        return twiml(gather("Sorry, I didn't catch that." if c["silence"] == 1 else "Are you still there?"))
    c["silence"] = 0
    if re.search(r"\b(bye|goodbye|hang up|that's all|that is all|nothing else)\b", text.lower()):
        calls.pop(sid, None)
        return twiml(say("Very well. Goodbye."), "<Hangup/>")
    log.info("Owner said: %s", text)
    c["task"] = asyncio.get_running_loop().create_task(brain.chat(text))
    c["waits"] = 0
    reply = await answer_within(c, 11)
    if reply is not None:
        return twiml(gather(reply))
    return twiml(say("One moment."), '<Redirect method="POST">/wait</Redirect>')


async def answer_within(c, seconds):
    """The reply if the AI finishes within `seconds`, else None (it keeps thinking in the background)."""
    task = c.get("task")
    if not task:
        return None
    await asyncio.wait({task}, timeout=seconds)
    if not task.done():
        return None
    c["task"] = None
    try:
        return task.result() or "Done."
    except Exception as e:
        return f"Something went wrong: {e}"


async def wait(request):
    """Twilio keeps checking back here while the AI thinks (its webhooks time out after 15 s)."""
    p = await check(request)
    if p is None:
        return twiml("<Hangup/>")
    c = calls.get(p.get("CallSid", ""))
    if not c or not c["task"]:
        return twiml(gather("How can I help?"))
    reply = await answer_within(c, 11)
    if reply is not None:
        return twiml(gather(reply))
    c["waits"] += 1
    if c["waits"] > 5:
        c["task"].cancel()
        c["task"] = None
        return twiml(gather("Sorry, that's taking too long. Anything else?"))
    return twiml(say("Still working on it.") if c["waits"] == 2 else "", '<Redirect method="POST">/wait</Redirect>')
