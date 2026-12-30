"""
Live weather for the glasses, via Open-Meteo (free, no API key, no account).
"""
import json
import logging
import urllib.request

log = logging.getLogger("orion.weather")

# WMO weather codes -> short label (https://open-meteo.com/en/docs -- "weather_code")
WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Cloudy",
    45: "Fog", 48: "Fog", 51: "Drizzle", 53: "Drizzle", 55: "Drizzle",
    61: "Rain", 63: "Rain", 65: "Heavy rain", 71: "Snow", 73: "Snow", 75: "Heavy snow",
    80: "Showers", 81: "Showers", 82: "Heavy showers", 95: "Storm", 96: "Storm", 99: "Storm",
}


def describe(lat, lon):
    """Returns a short string like "19C Cloudy", or raises on failure."""
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           f"&current=temperature_2m,weather_code&temperature_unit=celsius")
    with urllib.request.urlopen(url, timeout=10) as r:
        data = json.loads(r.read().decode())
    cur = data.get("current", {})
    temp = cur.get("temperature_2m")
    code = cur.get("weather_code")
    if temp is None:
        raise RuntimeError("No weather data in the response.")
    label = WMO.get(code, "")
    return f"{round(temp)}\u00b0C {label}".strip()
