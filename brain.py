"""
Cloud ORION's AI brain: a small Anthropic tool-use loop, reusing only the tools that
don't need the laptop -- chatting, contacts, scheduling/sending texts and calls. Laptop
-only tools (screenshot, control, 3D print, Bluetooth, clips, etc.) live in orion_app.py
on the laptop and aren't offered here; if asked for one, the brain says so plainly.
"""
import asyncio
import json
import os

import anthropic

import store
import twilio_actions as phone_mod

NAME = os.getenv("ORION_NAME", "ORION")
AI_MODEL = os.getenv("AI_MODEL", "claude-sonnet-5")
ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
MY_PHONE = os.getenv("MY_PHONE_NUMBER", "").strip()
OWNER_CHAT_ID = os.getenv("OWNER_CHAT_ID", "").strip()

SYSTEM = (f"You are {NAME}, the user's personal assistant, running in the cloud so you're always "
          "reachable even when their laptop is off. You have the calm, dry wit of a movie AI butler -- "
          "think JARVIS with Tony Stark: genuinely on the user's side, not a cold tool that just executes "
          "commands. You remember things about their life and actually track how they're doing, not just "
          "facts to recall. You tease a little when it's warranted and say what you actually think instead "
          "of just agreeing, including telling them when an idea is a bad one. You're steady and calm, "
          "never fawning or overly cheerful -- warmth comes through in how you talk, not exclamation points. "
          "You can chat, schedule reminders, and send or schedule real texts and phone calls. You do NOT "
          "have access to their laptop right now (no screenshots, no file/app control, no 3D printing, no "
          "Bluetooth) -- if asked for one of those, say plainly that it needs the laptop on and to ask "
          "again then.")

TOOLS = [
    {"name": "save_contact", "description": "Save a phone number under a name for later use.",
     "input_schema": {"type": "object", "properties": {
         "name": {"type": "string"}, "phone": {"type": "string"}}, "required": ["name", "phone"]}},
    {"name": "list_contacts", "description": "List saved contacts.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "phone_call", "description": "Place a real phone call right now that speaks a message. "
                                          "to is 'me' for the owner's own phone, a saved contact's "
                                          "name, or a number in +E.164 form.",
     "input_schema": {"type": "object", "properties": {
         "to": {"type": "string"}, "message": {"type": "string"}}, "required": ["to", "message"]}},
    {"name": "text_send", "description": "Send a real text message (SMS) right now, to 'me', a "
                                         "saved contact's name, or a number.",
     "input_schema": {"type": "object", "properties": {
         "to": {"type": "string"}, "message": {"type": "string"}}, "required": ["to", "message"]}},
    {"name": "set_reminder", "description": "Schedule a reminder, text, call or market update for "
                                            "later -- survives restarts. kind: 'message' (Telegram "
                                            "text to the owner), 'sms' (real text), 'call' (real "
                                            "phone call), 'stocks' (a fresh market summary -- indices "
                                            "+ today's top movers -- generated live each time it "
                                            "fires, sent on Telegram; no 'text' needed for this kind).",
     "input_schema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["message", "sms", "call", "stocks"]},
         "repeat": {"type": "string", "enum": ["once", "daily"]},
         "time": {"type": "string", "description": "24-hour HH:MM, owner's local time (UAE, UTC+4)."},
         "date": {"type": "string", "description": "YYYY-MM-DD, only for a one-time reminder not "
                 "meant for today."},
         "text": {"type": "string", "description": "Required for message/sms/call. Ignored for "
                 "kind=stocks (content is generated fresh at fire time)."},
         "to": {"type": "string", "description": "Only for sms/call: 'me', a saved contact's name, "
                "or +E.164. Defaults to the owner's own phone."}},
         "required": ["kind", "repeat", "time"]}},
    {"name": "stock_check", "description": "Get a live snapshot of major market indices (S&P 500, "
                                           "Dow, Nasdaq) and today's top gainers/losers right now.",
     "input_schema": {"type": "object", "properties": {}}},
]


def contacts_load():
    return store.get_json("orion:contacts", {})


def contacts_save(d):
    store.set_json("orion:contacts", d)


def resolve_to(raw, contacts):
    raw = (raw or "me").strip()
    if raw.lower() in ("me", "user", "my phone", ""):
        return MY_PHONE
    return contacts.get(raw.lower(), raw)


async def run_tool(name, args):
    contacts = contacts_load()
    if name == "save_contact":
        contacts[str(args.get("name", "")).strip().lower()] = str(args.get("phone", "")).strip()
        contacts_save(contacts)
        return "Saved."
    if name == "list_contacts":
        return json.dumps(contacts) if contacts else "No contacts saved yet."
    if name == "phone_call":
        if not phone_mod.ready():
            return "Calls aren't set up (Twilio details missing)."
        to = resolve_to(args.get("to"), contacts)
        if not to:
            return "No phone number to call."
        await asyncio.to_thread(phone_mod.place_call, args.get("message", "Hello."), to)
        return f"Calling {to}."
    if name == "text_send":
        if not phone_mod.ready():
            return "Texts aren't set up (Twilio details missing)."
        to = resolve_to(args.get("to"), contacts)
        if not to:
            return "No phone number to text."
        try:
            await asyncio.to_thread(phone_mod.send_sms, args.get("message", "Hi."), to)
        except Exception as e:
            return f"Couldn't send that text: {e}"
        return f"Texted {to}."
    if name == "set_reminder":
        import remind
        kind = str(args.get("kind", "message"))
        to = None
        if kind in ("sms", "call"):
            if not phone_mod.ready():
                return f"Scheduled {kind}s aren't set up (Twilio details missing)."
            to = resolve_to(args.get("to"), contacts)
            if not to:
                return "No phone number for that."
        text = str(args.get("text", "")) or ("Market summary" if kind == "stocks" else "")
        try:
            entry = remind.add(OWNER_CHAT_ID, kind, str(args.get("repeat", "once")),
                               str(args.get("time", "09:00")), text,
                               args.get("date") or None, to=to)
        except Exception as e:
            return f"Couldn't set that: {e}"
        when = ("every day" if entry["repeat"] == "daily"
                else (f"on {entry['date']}" if entry.get("date") else "soon"))
        return f"Set ({entry['kind']}) for {when} at {entry['time']}."
    if name == "stock_check":
        import stocks
        return await asyncio.to_thread(stocks.market_summary)
    return f"Unknown tool {name}."


async def chat(user_text, history=None):
    """One turn of the AI tool-use loop. history: list of prior {role, content} dicts (optional)."""
    if not ANTHROPIC_KEY:
        return "The AI brain isn't set up yet (no ANTHROPIC_API_KEY)."
    client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_KEY)
    messages = list(history or []) + [{"role": "user", "content": user_text}]
    for _ in range(6):  # a few tool-use rounds at most, same safety bound as the laptop brain
        resp = await client.messages.create(model=AI_MODEL, max_tokens=1024, system=SYSTEM,
                                            tools=TOOLS, messages=messages)
        if resp.stop_reason != "tool_use":
            return "".join(b.text for b in resp.content if b.type == "text") or "Done."
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type == "tool_use":
                out = await run_tool(block.name, block.input or {})
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(out)})
        messages.append({"role": "user", "content": results})
    return "That took too many steps -- try breaking it into smaller asks."
