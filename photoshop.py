"""
Photo editing via Pollinations' free "kontext" image-edit model -- no API key needed. Pollinations
fetches the input photo itself rather than accepting an upload, so it needs a public URL; main.py's
temp-image route briefly hosts the photo here so this can point Pollinations at it.
"""
import random
import urllib.parse

import aiohttp

EDIT_URL = "https://image.pollinations.ai/prompt/{p}?model=kontext&image={img}&nologo=true&private=true&seed={seed}"


def _is_image(data):
    if not data or len(data) < 800:
        return False
    return (data[:2] == b"\xff\xd8"                       # JPEG
            or data[:8] == b"\x89PNG\r\n\x1a\n"           # PNG
            or data[:6] in (b"GIF87a", b"GIF89a")         # GIF
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))  # WEBP


async def edit(image_url, prompt, timeout=90):
    """image_url: a public URL Pollinations can fetch. Returns edited image bytes, or raises with a
    short, honest message."""
    prompt = " ".join((prompt or "").split()).strip()
    if not prompt:
        raise RuntimeError("no instructions given for the edit")
    p = urllib.parse.quote(prompt[:600], safe="")
    img = urllib.parse.quote(image_url, safe="")
    url = EDIT_URL.format(p=p, img=img, seed=random.randint(1, 9_999_999))
    headers = {"User-Agent": "Mozilla/5.0 ORION/1.0", "Accept": "image/*"}
    async with aiohttp.ClientSession() as session:
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout), ssl=False) as r:
            if r.status == 429:
                raise RuntimeError("the free photo-editing service is busy right now -- try again shortly.")
            if r.status >= 400:
                raise RuntimeError(f"photo-editing service error ({r.status}).")
            data = await r.read()
    if not _is_image(data):
        raise RuntimeError("the service didn't return a usable image.")
    return data
