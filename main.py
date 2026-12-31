# -*- coding: utf-8 -*-
"""שיאי מזג האוויר בארץ - שלוחת API לימות המשיח."""
import asyncio
import datetime as dt
import logging
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

log = logging.getLogger("records")
TZ = ZoneInfo("Asia/Jerusalem")
URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
AGENT = "weather-records/1.0 (https://github.com/a0733641352-bit/weather-records)"

# שם|קו רוחב|קו אורך
PLACES = """החרמון|33.416|35.857
מטולה|33.28|35.58
קריית שמונה|33.207|35.57
קצרין|32.99|35.69
צפת|32.965|35.496
טבריה|32.79|35.53
כרמיאל|32.914|35.292
נהריה|33.0|35.095
חיפה|32.794|34.99
עפולה|32.61|35.29
בית שאן|32.5|35.5
חדרה|32.434|34.919
נתניה|32.332|34.856
בני ברק|32.084|34.834
תל אביב|32.085|34.782
אלעד|32.052|34.951
ראשון לציון|31.973|34.789
אריאל|32.106|35.17
מודיעין עילית|31.93|35.04
ירושלים|31.768|35.214
בית שמש|31.731|34.989
ביתר עילית|31.696|35.116
חברון|31.53|35.098
אשדוד|31.804|34.655
אשקלון|31.669|34.571
קריית גת|31.61|34.764
באר שבע|31.253|34.791
ערד|31.26|35.21
עין גדי|31.46|35.39
נווה זוהר|31.15|35.36
דימונה|31.07|35.03
מצפה רמון|30.61|34.8
עין יהב|30.67|35.2
יטבתה|29.89|35.06
אילת|29.558|34.952"""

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
            r = await client.get(URL, params={"lat": lat, "lon": lon})
            r.raise_for_status()
            return summarize(name, r.json())

    return await asyncio.gather(*(one(line) for line in PLACES.splitlines()))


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
    # בסיום ההשמעה חוזרים שלוחה אחת אחורה
    return f"id_list_message=t-{text}&go_to_folder=.."
