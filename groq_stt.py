"""
Speech-to-text via Groq's Whisper endpoint (OpenAI-compatible) -- reuses the same
GROQ_API_KEY the laptop's orion_groq.py already uses for its alternate text brain, so
no new account is needed for the glasses' voice input.
"""
import os

import aiohttp

GROQ_KEY = (os.getenv("GROQ_API_KEY") or os.getenv("GROQ_KEY") or "").strip()
GROQ_STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo").strip()
URL = "https://api.groq.com/openai/v1/audio/transcriptions"


def ready():
    return bool(GROQ_KEY)


async def transcribe(wav_bytes):
    """wav_bytes: a complete WAV file's bytes. Returns the transcribed text, or raises."""
    if not ready():
        raise RuntimeError("Speech-to-text isn't set up (GROQ_API_KEY missing).")
    form = aiohttp.FormData()
    form.add_field("file", wav_bytes, filename="audio.wav", content_type="audio/wav")
    form.add_field("model", GROQ_STT_MODEL)
    headers = {"Authorization": f"Bearer {GROQ_KEY}"}
    async with aiohttp.ClientSession() as session:
        async with session.post(URL, data=form, headers=headers,
                                timeout=aiohttp.ClientTimeout(total=30)) as r:
            data = await r.json(content_type=None)
            if r.status != 200:
                msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else str(data)
                raise RuntimeError(f"Transcription failed: {msg}")
            return (data.get("text") or "").strip()
