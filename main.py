# -*- coding: utf-8 -*-
"""שיאי מזג האוויר בארץ - שלוחת API לימות המשיח."""
import asyncio
import datetime as dt
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

log = logging.getLogger("records")
TZ = ZoneInfo("Asia/Jerusalem")
URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
AGENT = "weather-records/1.0 (https://github.com/a0733641352-bit/weather-records)"

# שם|קו רוחב|קו אורך, שורה לכל יישוב
PLACES = Path(__file__).with_name("places.txt").read_text(encoding="utf-8").strip()

# כל אזורי ההתרעה של פיקוד העורף עם קואורדינטות (מתוך eladnava/pikud-haoref-api)
ALL_URL = ("https://raw.githubusercontent.com/eladnava/pikud-haoref-api/"
           "68aef3e65ce95df0d34f43610a6b212456a73051/cities.json")


def merge_places(base: str, cities: list) -> str:
    """מוסיף ליישובים שבקובץ את שאר היישובים, בלי כפילויות ואזורי תעשייה."""
    lines = base.splitlines()
    names = {line.split("|")[0] for line in lines}
    spots = {tuple(round(float(v), 2) for v in line.split("|")[1:]) for line in lines}
    for c in cities:
        if not c.get("lat") or not c.get("lng") or "תעשי" in c["name"]:
            continue
        name = c["name"].split(" - ")[0]
        name = re.sub(r"[\"'׳״.()]", "", name)
        name = " ".join(re.sub(r"[-,&=/]", " ", name).split())
        spot = (round(c["lat"], 2), round(c["lng"], 2))
        if name in names or spot in spots:
            continue
        names.add(name)
        spots.add(spot)
        # MET Norway מקבל עד 4 ספרות אחרי הנקודה
        lines.append(f"{name}|{c['lat']:.4f}|{c['lng']:.4f}")
    return "\n".join(lines)


ONES_F = ",אחת,שתיים,שלוש,ארבע,חמש,שש,שבע,שמונה,תשע,עשר,אחת עשרה,שתים עשרה,שלוש עשרה,ארבע עשרה,חמש עשרה,שש עשרה,שבע עשרה,שמונה עשרה,תשע עשרה".split(",")
ONES_M = ",אחד,שניים,שלושה,ארבעה,חמישה,שישה,שבעה,שמונה,תשעה,עשרה,אחד עשר,שנים עשר,שלושה עשר,ארבעה עשר,חמישה עשר,שישה עשר,שבעה עשר,שמונה עשר,תשעה עשר".split(",")
TENS = ",,עשרים,שלושים,ארבעים,חמישים,שישים,שבעים,שמונים,תשעים".split(",")


def number(n: int, ones) -> str:
    if n == 0:
        return "אפס"
    if n < 0:
        return "מינוס " + number(-n, ones)
    if n >= 100:
        rest = n - 100
        return "מאה" if not rest else "מאה ו" + number(rest, ones)
    if n < 20:
        return ones[n]
    t, u = divmod(n, 10)
    return TENS[t] + (" ו" + ones[u] if u else "")


def degrees(x: float) -> str:
    n = round(x)
    return {1: "מעלה אחת", 2: "שתי מעלות"}.get(n) or number(n, ONES_F) + " מעלות"


def percent(x: float) -> str:
    return number(round(x), ONES_M) + " אחוזים"


def kmh(x: float) -> str:
    return number(round(x), ONES_M) + " קילומטרים לשעה"


def summarize(name: str, payload: dict) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    rows = [(dt.datetime.fromisoformat(i["time"].replace("Z", "+00:00")),
             i["data"]["instant"]["details"]) for i in payload["properties"]["timeseries"]]
    cur = min(rows, key=lambda r: abs(r[0] - now))[1]
    today = now.astimezone(TZ).date()

    def temps(day):
        return [d["air_temperature"] for t, d in rows if t.astimezone(TZ).date() == day]

    t0, t1 = temps(today), temps(today + dt.timedelta(days=1))
    return {"name": name, "temp": cur["air_temperature"], "hum": cur["relative_humidity"],
            "wind": cur["wind_speed"] * 3.6,
            "max0": max(t0 or [cur["air_temperature"]]),
            "min0": min(t0 or [cur["air_temperature"]]),
            "max1": max(t1), "min1": min(t1), "range1": max(t1) - min(t1)}


def build_text(data: list) -> str:
    def top(key, func=max):
        best = func(data, key=lambda d: d[key])
        return best["name"], best[key]

    hot, cold = top("temp"), top("temp", min)
    items = [
        ("המקום החם ביותר כעת", hot, degrees),
        ("המקום הקר ביותר כעת", cold, degrees),
        ("הרוח החזקה ביותר", top("wind"), kmh),
        ("הלחות הגבוהה ביותר", top("hum"), percent),
        ("הלחות הנמוכה ביותר", top("hum", min), percent),
        ("הטמפרטורה הגבוהה ביותר בהמשך היום", top("max0"), degrees),
        ("הטמפרטורה הנמוכה ביותר בהמשך היום", top("min0", min), degrees),
        ("המקום החם ביותר מחר", top("max1"), degrees),
        ("המקום הקר ביותר מחר", top("min1", min), degrees),
        ("ההפרש הגדול ביותר בין יום ללילה מחר", top("range1"), degrees),
    ]
    parts = ["שיאי מזג האוויר בארץ"]
    parts += [f"{title}, {name}, {say(value)}" for title, (name, value), say in items]
    parts.append("הטמפרטורה הממוצעת בארץ כעת, " + degrees(sum(d["temp"] for d in data) / len(data)))
    parts.append("הפער בין החם ביותר לקר ביותר, " + degrees(hot[1] - cold[1]))
    return ", ".join(parts)


async def fetch_all(client: httpx.AsyncClient) -> list:
    limit = asyncio.Semaphore(4)

    async def one(line):
        name, lat, lon = line.split("|")
        async with limit:
            # עד 16 בקשות בשנייה (המגבלה של MET Norway היא 20)
            await asyncio.sleep(0.25)
            try:
                r = await client.get(URL, params={"lat": lat, "lon": lon})
                r.raise_for_status()
                return summarize(name, r.json())
            except Exception:
                log.warning("failed: %s", name, exc_info=True)
                return None

    places = PLACES
    try:
        r = await client.get(ALL_URL)
        r.raise_for_status()
        places = merge_places(PLACES, r.json())
    except Exception:
        log.warning("full list unavailable, using places.txt", exc_info=True)
    lines = places.splitlines()
    log.info("checking %d places", len(lines))
    data = [d for d in await asyncio.gather(*(one(line) for line in lines)) if d]
    # תקלה ביישוב בודד לא עוצרת הכל, אבל נדרש רוב היישובים
    if len(data) < len(lines) * 0.8:
        raise RuntimeError(f"only {len(data)} of {len(lines)} places")
    return data


CACHE = {"text": None, "at": None}


async def refresh_loop():
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": AGENT}) as client:
        while True:
            try:
                CACHE["text"] = build_text(await fetch_all(client))
                CACHE["at"] = dt.datetime.now(dt.timezone.utc)
                wait = 3 * 3600
            except Exception:
                log.exception("refresh failed")
                wait = 300
            await asyncio.sleep(wait)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(refresh_loop())
    yield
    task.cancel()


app = FastAPI(title="Weather Records IVR", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "ready": CACHE["text"] is not None}


@app.api_route("/yemot/records", methods=["GET", "POST"], response_class=PlainTextResponse)
async def records():
    age_ok = CACHE["at"] and dt.datetime.now(dt.timezone.utc) - CACHE["at"] < dt.timedelta(hours=6)
    text = CACHE["text"] if age_ok else "הנתונים בטעינה, נסו שוב בעוד דקה"
    # המעבר בסיום מוגדר בשלוחה (api_end_goto)
    return f"id_list_message=t-{text}"
