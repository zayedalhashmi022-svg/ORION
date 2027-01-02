"""Compatibility for older cloud clients. ORION Comics now reads files locally."""
async def write(*args, **kwargs):
    return {"error": "Open ORION Comics and import a CBZ or page images on your phone."}

async def draw(*args, **kwargs):
    raise ValueError("Cloud generation retired. Open ORION Comics to read local pages.")
