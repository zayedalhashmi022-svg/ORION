"""
Text-to-speech for ORION's Telegram replies, via edge-tts: Microsoft's free neural
voices, no API key or account needed. (Phone calls use Twilio's own built-in neural
voice instead -- see twilio_actions.CALL_VOICE -- and the desktop app already has its
own optional ElevenLabs voice support; this module is Telegram-only.)
"""
import logging
import os

log = logging.getLogger("orion.tts")

VOICE = os.getenv("TTS_VOICE", "en-GB-RyanNeural")


def ready():
    return True  # no account/key needed -- edge-tts always "works" unless the network is down


async def synthesize(text: str) -> bytes:
    """Returns MP3 bytes, or raises on failure (network hiccup, service down, etc.)."""
    import edge_tts
    chunks = []
    communicate = edge_tts.Communicate(text, VOICE)
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            chunks.append(chunk["data"])
    if not chunks:
        raise RuntimeError("No audio came back.")
    return b"".join(chunks)
