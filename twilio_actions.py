"""
Direct Twilio actions (place a call, send a text) -- shared by the AI brain's tools and
the inbound-call webhook handlers in phone.py, so neither module needs to import the other.
"""
import os
import re
import urllib.parse
from xml.sax.saxutils import escape as xe

TWILIO_SID = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_FROM = os.getenv("TWILIO_FROM_NUMBER", "").strip()
MY_PHONE = os.getenv("MY_PHONE_NUMBER", "").strip()
CALL_VOICE = os.getenv("CALL_VOICE", "Polly.Brian-Neural")  # calm, deep, JARVIS-ish British neural voice
NAME = os.getenv("ORION_NAME", "ORION")
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")  # this service's own https URL, e.g. https://orion.onrender.com


def ready():
    return bool(TWILIO_SID and TWILIO_TOKEN and TWILIO_FROM and MY_PHONE)


def place_call(message, to):
    from twilio.rest import Client

    client = Client(TWILIO_SID, TWILIO_TOKEN)
    if re.sub(r"\D", "", to) == re.sub(r"\D", "", MY_PHONE) and PUBLIC_URL:
        url = PUBLIC_URL + "/voice?" + urllib.parse.urlencode({"msg": message})
        return client.calls.create(to=to, from_=TWILIO_FROM, method="POST", url=url).sid
    msg = xe(message)
    twiml = (f'<Response><Pause length="1"/><Say voice="{CALL_VOICE}">This is {xe(NAME)}. {msg}</Say>'
             f'<Pause length="1"/><Say voice="{CALL_VOICE}">Repeating. {msg}</Say></Response>')
    return client.calls.create(to=to, from_=TWILIO_FROM, twiml=twiml).sid


def send_sms(body, to):
    from twilio.rest import Client

    client = Client(TWILIO_SID, TWILIO_TOKEN)
    return client.messages.create(body=body, from_=TWILIO_FROM, to=to).sid
