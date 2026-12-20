"""Draw a Kindle Paperwhite 2 weather dashboard (758x1024, 16 greys).

Usage:
  python render.py                # fetch live data from Open-Meteo
  python render.py --sample       # use built-in sample data (offline preview)

Environment variables (both optional, set as GitHub Actions secrets):
  CALENDAR_ICS_URL   Google Calendar "secret address in iCal format"; adds a calendar section
  DASH_PATH          long random folder name; the site is published only under /<DASH_PATH>/
                     so the dashboard (and calendar) isn't at a guessable address

Writes into ./public/<DASH_PATH>/:
  screen-<stamp>.png   the dashboard image (new name each run so the Kindle re-downloads)
  latest.png           same image, fixed name, for previewing in a browser
  api/display          JSON the TRMNL KOReader plugin reads (image_url, filename, refresh_rate)
  index.html           simple preview page
"""
import json
import math
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text())
OUT = ROOT / "public"
FONTS = ROOT / "fonts"

W, H = 758, 1024          # Paperwhite 2 portrait resolution
S = 3                     # supersampling factor for smooth edges
M = 34                    # outer margin

# 16-level-friendly greys (multiples of 17)
BLACK, DARK, MID, LIGHT, PALE, WHITE = 0, 68, 119, 187, 221, 255

_font_cache = {}


def font(name, size):
    key = (name, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(str(FONTS / f"{name}.otf"), int(size * S))
    return _font_cache[key]


def P(*v):
    """Scale final-pixel coordinates to the supersampled canvas."""
    return tuple(int(round(x * S)) for x in v)


# ---------------------------------------------------------------- weather codes
def describe(code):
    code = int(code)
    table = {
        0: ("Clear", "clear"), 1: ("Mainly clear", "clear"), 2: ("Partly cloudy", "partly"),
        3: ("Overcast", "cloud"), 45: ("Fog", "fog"), 48: ("Freezing fog", "fog"),
        51: ("Light drizzle", "drizzle"), 53: ("Drizzle", "drizzle"), 55: ("Heavy drizzle", "drizzle"),
        56: ("Freezing drizzle", "drizzle"), 57: ("Freezing drizzle", "drizzle"),
        61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
        66: ("Freezing rain", "rain"), 67: ("Freezing rain", "rain"),
        71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow grains", "snow"),
        80: ("Light showers", "rain"), 81: ("Showers", "rain"), 82: ("Heavy showers", "rain"),
        85: ("Snow showers", "snow"), 86: ("Snow showers", "snow"),
        95: ("Thunderstorm", "thunder"), 96: ("Thunderstorm", "thunder"), 99: ("Thunderstorm", "thunder"),
    }
    return table.get(code, ("Unknown", "cloud"))


# ---------------------------------------------------------------- icons
def _cloud(d, cx, cy, r, stroke):
    """Cloud centred at (cx, cy) with overall half-width ~ 1.6r (supersampled units)."""
    parts = [(-0.75 * r, 0.15 * r, 0.55 * r), (0.0, -0.25 * r, 0.75 * r), (0.8 * r, 0.2 * r, 0.5 * r)]
    base = (cx - 1.3 * r, cy + 0.05 * r, cx + 1.3 * r, cy + 0.7 * r)
    for grow, fill in ((stroke, BLACK), (0, WHITE)):
        for dx, dy, pr in parts:
            rr = pr + grow
            d.ellipse((cx + dx - rr, cy + dy - rr, cx + dx + rr, cy + dy + rr), fill=fill)
        d.rounded_rectangle((base[0] - grow, base[1] - grow, base[2] + grow, base[3] + grow),
                            radius=0.33 * r + grow, fill=fill)


def _sun(d, cx, cy, r, stroke, rays=True):
    if rays:
        for i in range(8):
            a = i * math.pi / 4
            x1, y1 = cx + math.cos(a) * r * 1.45, cy + math.sin(a) * r * 1.45
            x2, y2 = cx + math.cos(a) * r * 1.95, cy + math.sin(a) * r * 1.95
            d.line((x1, y1, x2, y2), fill=BLACK, width=int(stroke))
            for (x, y) in ((x1, y1), (x2, y2)):
                d.ellipse((x - stroke / 2, y - stroke / 2, x + stroke / 2, y + stroke / 2), fill=BLACK)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLACK)
    d.ellipse((cx - r + stroke, cy - r + stroke, cx + r - stroke, cy + r - stroke), fill=WHITE)


def _moon(d, cx, cy, r, stroke):
    """Filled crescent moon."""
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLACK)
    o = r * 0.62
    d.ellipse((cx - r + o, cy - r - o * 0.45, cx + r + o, cy + r - o * 0.45), fill=WHITE)


def icon(d, kind, cx, cy, size, night=False):
    """Draw a weather icon. cx, cy, size in final pixels."""
    cx, cy, size = cx * S, cy * S, size * S
    st = max(2 * S, size * (0.06 if size > 100 * S else 0.08))
    if kind == "clear":
        if night:
            _moon(d, cx, cy, size * 0.34, st)
        else:
            _sun(d, cx, cy, size * (0.25 if size > 100 * S else 0.2), st)
        return
    if kind == "partly":
        if night:
            _moon(d, cx - size * 0.14, cy - size * 0.16, size * 0.24, st)
        else:
            _sun(d, cx - size * 0.14, cy - size * 0.14, size * 0.17, st)
        _cloud(d, cx + size * 0.06, cy + size * 0.1, size * 0.24, st)
        return
    lift = 0 if kind in ("cloud",) else size * 0.12
    _cloud(d, cx, cy - lift, size * 0.27, st)
    by = cy - lift + size * 0.27 * 0.7 + st * 2.2
    if kind in ("rain", "drizzle"):
        n = 3
        for i in range(n):
            x = cx + (i - 1) * size * 0.2
            if kind == "rain":
                d.line((x, by, x - size * 0.07, by + size * 0.2), fill=BLACK, width=int(st))
            else:
                for k in range(2):
                    yy = by + k * size * 0.12
                    rr = st * 0.75
                    d.ellipse((x - k * size * 0.04 - rr, yy - rr, x - k * size * 0.04 + rr, yy + rr), fill=BLACK)
    elif kind == "snow":
        for i in range(3):
            x, y, rr = cx + (i - 1) * size * 0.22, by + size * 0.11, size * 0.085
            for a in (0, 60, 120):
                t = math.radians(a)
                d.line((x - math.cos(t) * rr, y - math.sin(t) * rr, x + math.cos(t) * rr, y + math.sin(t) * rr),
                       fill=BLACK, width=int(st * 0.6))
    elif kind == "thunder":
        x, y, s2 = cx, by - st * 1.5, size * 0.34
        d.polygon([(x + s2 * 0.15, y), (x - s2 * 0.35, y + s2 * 0.6), (x, y + s2 * 0.6),
                   (x - s2 * 0.2, y + s2 * 1.1), (x + s2 * 0.45, y + s2 * 0.4), (x + s2 * 0.05, y + s2 * 0.4),
                   (x + s2 * 0.35, y)], fill=BLACK)
    elif kind == "fog":
        for i in range(2):
            y = by + i * size * 0.11
            d.line((cx - size * 0.3 + i * size * 0.08, y, cx + size * 0.3 - (1 - i) * size * 0.08, y),
                   fill=BLACK, width=int(st))


# ---------------------------------------------------------------- text helpers
def text(d, xy, s, f, fill=BLACK, anchor="la"):
    d.text(P(*xy), s, font=f, fill=fill, anchor=anchor)


def text_w(d, s, f):
    return d.textlength(s, font=f) / S


def compass(deg):
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return dirs[int((deg % 360) / 45 + 0.5) % 8]


def uv_label(uv):
    if uv < 3: return "Low"
    if uv < 6: return "Moderate"
    if uv < 8: return "High"
    if uv < 11: return "Very high"
    return "Extreme"


def deg(v):
    return f"{round(v)}°"


# ---------------------------------------------------------------- data
def fetch():
    q = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={CFG['latitude']}&longitude={CFG['longitude']}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,"
        "wind_speed_10m,wind_direction_10m"
        "&hourly=temperature_2m,precipitation_probability,weather_code,is_day"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,uv_index_max,"
        "precipitation_probability_max"
        f"&timezone={CFG['timezone']}&forecast_days=7&wind_speed_unit=kmh"
    )
    with urllib.request.urlopen(q, timeout=30) as r:
        return json.load(r)


def sample():
    tz = ZoneInfo(CFG["timezone"])
    now = datetime.now(tz).replace(minute=0, second=0, microsecond=0)
    start = now.replace(hour=0)
    hours = [start + timedelta(hours=i) for i in range(24 * 7)]
    temps, pops, codes, isday = [], [], [], []
    for t in hours:
        h = t.hour + t.minute / 60
        day = (t - start).days
        temps.append(21 + 5 * math.sin((h - 9) / 24 * 2 * math.pi) + day * 0.3)
        pops.append(max(0, int(60 * math.sin((h - 14) / 5 * math.pi))) if day == 0 and 14 <= h <= 19 else 0)
        codes.append(2 if 11 <= h <= 16 else (0 if day != 2 else 61))
        isday.append(1 if 7 <= h < 18 else 0)
    days = [start + timedelta(days=i) for i in range(7)]
    return {
        "current": {"temperature_2m": 24.3, "relative_humidity_2m": 58, "apparent_temperature": 25.6,
                    "is_day": 1, "weather_code": 2, "wind_speed_10m": 14.2, "wind_direction_10m": 315},
        "hourly": {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in hours], "temperature_2m": temps,
                   "precipitation_probability": pops, "weather_code": codes, "is_day": isday},
        "daily": {"time": [d.strftime("%Y-%m-%d") for d in days],
                  "weather_code": [2, 3, 61, 1, 0, 0, 2],
                  "temperature_2m_max": [27, 26, 23, 25, 27, 28, 28],
                  "temperature_2m_min": [19, 19, 18, 18, 19, 20, 21],
                  "sunrise": [d.strftime("%Y-%m-%dT07:01") for d in days],
                  "sunset": [d.strftime("%Y-%m-%dT17:36") for d in days],
                  "uv_index_max": [6.1, 5.2, 3.0, 6.0, 6.3, 6.4, 6.2],
                  "precipitation_probability_max": [0, 30, 70, 10, 0, 0, 0]},
    }



def fetch_calendar(now, url=None):
    """Return upcoming events (today and tomorrow) from a Google Calendar iCal URL."""
    url = url or os.environ.get("CALENDAR_ICS_URL", "").strip()
    if not url:
        return None
    import icalendar
    import recurring_ical_events
    req = urllib.request.Request(url, headers={"User-Agent": "kindle-dashboard"})
    with urllib.request.urlopen(req, timeout=30) as r:
        cal = icalendar.Calendar.from_ical(r.read())
    return events_between(cal, now)


def events_between(cal, now):
    import recurring_ical_events
    tz = now.tzinfo
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start_today + timedelta(days=2)
    out = []
    for ev in recurring_ical_events.of(cal).between(start_today, end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        if str(ev.get("TRANSP", "")).upper() == "TRANSPARENT" and not ev.get("SUMMARY"):
            continue
        ds, de = ev.get("DTSTART").dt, ev.get("DTEND").dt if ev.get("DTEND") else None
        all_day = not isinstance(ds, datetime)
        if all_day:
            s_dt = datetime(ds.year, ds.month, ds.day, tzinfo=tz)
            e_dt = datetime(de.year, de.month, de.day, tzinfo=tz) if de else s_dt + timedelta(days=1)
        else:
            s_dt = ds.astimezone(tz) if ds.tzinfo else ds.replace(tzinfo=tz)
            e_dt = (de.astimezone(tz) if de.tzinfo else de.replace(tzinfo=tz)) if de else s_dt
        if e_dt <= now:          # already finished
            continue
        title = str(ev.get("SUMMARY", "(No title)")).strip() or "(No title)"
        out.append({"start": s_dt, "end": e_dt, "all_day": all_day, "title": title,
                    "location": str(ev.get("LOCATION", "")).strip()})
    out.sort(key=lambda e: (e["start"].date(), not e["all_day"], e["start"]))
    return out


def sample_events(now):
    t = now.replace(minute=0, second=0, microsecond=0)
    d0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [
        {"start": d0, "end": d0 + timedelta(days=1), "all_day": True, "title": "Mum's birthday", "location": ""},
        {"start": t + timedelta(hours=2), "end": t + timedelta(hours=3), "all_day": False,
         "title": "Physics revision", "location": "Library"},
        {"start": t + timedelta(hours=6), "end": t + timedelta(hours=7, minutes=30), "all_day": False,
         "title": "Football with friends", "location": ""},
        {"start": d0 + timedelta(days=1, hours=9), "end": d0 + timedelta(days=1, hours=10), "all_day": False,
         "title": "ESAT mock paper", "location": ""},
        {"start": d0 + timedelta(days=1, hours=16), "end": d0 + timedelta(days=1, hours=17), "all_day": False,
         "title": "EPQ meeting", "location": ""},
    ]


def fit(d, s, f, maxw):
    """Trim text with an ellipsis so it fits maxw final pixels."""
    if text_w(d, s, f) <= maxw:
        return s
    while s and text_w(d, s + "…", f) > maxw:
        s = s[:-1]
    return s.rstrip() + "…"

# ---------------------------------------------------------------- drawing
def render_portrait(data, now, events=None):
    """events: None = no calendar configured; [] = calendar configured but nothing coming up."""
    img = Image.new("L", (W * S, H * S), WHITE)
    d = ImageDraw.Draw(img)
    cur, hourly, daily = data["current"], data["hourly"], data["daily"]
    cal = events is not None

    # ------------------------------------------------ layout (final pixels)
    if cal:
        L = dict(icon_cy=212, icon=160, temp_base=232, temp_size=120, label_y=246, feels_y=282,
                 stats=(318, 394), hourly=598, chart_h=60, daily=778, days=5, row_h=35)
    else:
        L = dict(icon_cy=232, icon=190, temp_base=250, temp_size=140, label_y=266, feels_y=304,
                 stats=(352, 434), hourly=454, chart_h=78, daily=666, days=7, row_h=40)

    # Header
    text(d, (M, 30), CFG["city"], font("Inter-Bold", 42))
    text(d, (M, 82), now.strftime("%A %-d %B"), font("Inter-Medium", 24), DARK)
    text(d, (W - M, 36), now.strftime("%H:%M"), font("Inter-SemiBold", 30), BLACK, "ra")
    text(d, (W - M, 82), "last updated", font("Inter-Regular", 20), MID, "ra")
    d.line(P(M, 124, W - M, 124), fill=BLACK, width=2 * S)

    # Hero: icon + big temperature
    label, kind = describe(cur["weather_code"])
    night = not cur.get("is_day", 1)
    icon(d, kind, M + 98, L["icon_cy"], L["icon"], night)
    tx = M + 220
    text(d, (tx - 6, L["temp_base"]), deg(cur["temperature_2m"]),
         font("InterDisplay-SemiBold", L["temp_size"]), BLACK, "ls")
    text(d, (tx, L["label_y"]), label, font("Inter-SemiBold", 30 if not cal else 28))
    hi, lo = daily["temperature_2m_max"][0], daily["temperature_2m_min"][0]
    text(d, (tx, L["feels_y"]), f"Feels like {deg(cur['apparent_temperature'])}   ·   H {deg(hi)}  L {deg(lo)}",
         font("Inter-Regular", 23 if not cal else 22), DARK)

    # Stats row
    y0, y1 = L["stats"]
    h = y1 - y0
    stats = [
        ("HUMIDITY", f"{round(cur['relative_humidity_2m'])}%", ""),
        ("WIND", f"{round(cur['wind_speed_10m'])} km/h", compass(cur["wind_direction_10m"])),
        ("UV INDEX", f"{round(daily['uv_index_max'][0])}", uv_label(daily["uv_index_max"][0])),
        ("SUNRISE · SUNSET", f"{daily['sunrise'][0][-5:]}  {daily['sunset'][0][-5:]}", ""),
    ]
    widths = [150, 170, 150, 0]
    widths[3] = (W - 2 * M) - sum(widths[:3])
    x = M
    d.rounded_rectangle(P(M, y0, W - M, y1), radius=14 * S, outline=BLACK, width=2 * S)
    lab_y, val_y = y0 + h * 0.17, y0 + h * 0.46
    for i, (lab, val, sub) in enumerate(stats):
        w = widths[i]
        if i:
            d.line(P(x, y0 + 14, x, y1 - 14), fill=LIGHT, width=2 * S)
        text(d, (x + 18, lab_y), lab, font("Inter-SemiBold", 15), MID)
        vf = font("Inter-SemiBold", 28 if not cal else 26)
        text(d, (x + 18, val_y), val, vf)
        if sub:
            text(d, (x + 18 + text_w(d, val, vf) + 8, val_y + 9), sub, font("Inter-Medium", 17), DARK)
        x += w

    # Calendar
    if cal:
        top = 412
        text(d, (M, top), "Calendar", font("Inter-SemiBold", 24))
        more = max(0, len(events) - 4)
        note = "today & tomorrow" + (f"  ·  +{more} more" if more else "")
        text(d, (W - M, top + 4), note, font("Inter-Regular", 16), MID, "ra")
        d.line(P(M, top + 38, W - M, top + 38), fill=BLACK, width=2 * S)
        rows, row_h, max_rows = [], 34, 4
        shown = events[:max_rows]
        if not shown:
            text(d, (M, top + 38 + row_h * 0.9), "Nothing on today or tomorrow", font("Inter-Regular", 21), MID, "lm")
        today = now.date()
        tf, nf, wf, lf = (font("Inter-SemiBold", 20), font("Inter-Medium", 21),
                          font("Inter-SemiBold", 14), font("Inter-Regular", 17))
        for k, ev in enumerate(shown):
            cy = top + 38 + row_h * k + row_h / 2 + 2
            is_tomorrow = ev["start"].date() > today and not (ev["start"] <= now)
            when = "All day" if ev["all_day"] else ev["start"].strftime("%H:%M")
            if not ev["all_day"] and ev["start"] <= now < ev["end"]:
                when = "Now"
            # day tag
            tag = "TMRW" if is_tomorrow else "TODAY"
            tw = text_w(d, tag, wf) + 12
            if is_tomorrow:
                d.rounded_rectangle(P(M, cy - 10, M + tw, cy + 10), radius=4 * S, outline=DARK, width=1 * S)
                text(d, (M + tw / 2, cy), tag, wf, DARK, "mm")
            else:
                d.rounded_rectangle(P(M, cy - 10, M + tw, cy + 10), radius=4 * S, fill=BLACK)
                text(d, (M + tw / 2, cy), tag, wf, WHITE, "mm")
            text(d, (M + 70, cy), when, tf, BLACK, "lm")
            x0 = M + 160
            loc = ev["location"]
            maxw = W - M - x0
            title = fit(d, ev["title"], nf, maxw - (0 if not loc else min(text_w(d, loc, lf) + 16, 190)))
            text(d, (x0, cy), title, nf, BLACK, "lm")
            if loc:
                lx = x0 + text_w(d, title, nf) + 12
                text(d, (lx, cy + 1), fit(d, loc, lf, W - M - lx), lf, MID, "lm")
            if k < len(shown) - 1:
                d.line(P(M, cy + row_h / 2 - 2, W - M, cy + row_h / 2 - 2), fill=PALE, width=1 * S)

    # Hourly chart (next 24 h)
    top = L["hourly"]
    text(d, (M, top), "Next 24 hours", font("Inter-SemiBold", 24))
    times = [datetime.fromisoformat(t).replace(tzinfo=now.tzinfo) for t in hourly["time"]]
    i0 = max(i for i, t in enumerate(times) if t <= now) if times[0] <= now else 0
    n = 25
    temps = hourly["temperature_2m"][i0:i0 + n]
    pops = hourly["precipitation_probability"][i0:i0 + n]
    hrs = times[i0:i0 + n]
    gx0, gx1 = M + 10, W - M - 10
    gy0 = top + 62 if not cal else top + 54
    gy1 = gy0 + L["chart_h"]
    tmin, tmax = min(temps), max(temps)
    span = max(tmax - tmin, 4)
    mid = (tmax + tmin) / 2
    tmin, tmax = mid - span / 2, mid + span / 2

    def gx(i): return gx0 + (gx1 - gx0) * i / (n - 1)
    def gy(t): return gy1 - (gy1 - gy0) * (t - tmin) / (tmax - tmin)

    bar_base = gy1 + (30 if not cal else 24)
    bar_h = 26 if not cal else 20
    if any((p or 0) >= 5 for p in pops):
        text(d, (W - M, top + 4), "bars = chance of rain", font("Inter-Regular", 16), MID, "ra")
    d.line(P(gx0, bar_base, gx1, bar_base), fill=PALE, width=1 * S)
    pts = [P(gx(i), gy(t)) for i, t in enumerate(temps)]
    d.polygon(pts + [P(gx(n - 1), bar_base), P(gx(0), bar_base)], fill=PALE)
    for i, p in enumerate(pops):
        if p and p >= 5:
            hh = bar_h * p / 100
            d.rectangle(P(gx(i) - 6, bar_base - hh, gx(i) + 6, bar_base), fill=MID)
    d.line(pts, fill=BLACK, width=4 * S, joint="curve")
    lf2, tf3 = font("Inter-Medium", 17), font("Inter-SemiBold", 19)
    for i in range(0, n, 3):
        x, y = gx(i), gy(temps[i])
        d.ellipse(P(x - 5, y - 5, x + 5, y + 5), fill=BLACK)
        d.ellipse(P(x - 2.5, y - 2.5, x + 2.5, y + 2.5), fill=WHITE)
        text(d, (x, y - 12), deg(temps[i]), tf3, BLACK, "ms")
        text(d, (x, bar_base + 22), "Now" if i == 0 else hrs[i].strftime("%H:%M"), lf2, DARK, "ms")

    # Daily forecast
    top = L["daily"]
    ndays, row_h = L["days"], L["row_h"]
    text(d, (M, top), f"{ndays}-day forecast", font("Inter-SemiBold", 24))
    d.line(P(M, top + 40, W - M, top + 40), fill=BLACK, width=2 * S)
    wmin = min(daily["temperature_2m_min"][:ndays])
    wmax = max(daily["temperature_2m_max"][:ndays])
    bar_x0, bar_x1 = 470, W - M - 62
    df, tf2 = font("Inter-Medium", 22), font("Inter-SemiBold", 22)
    for k in range(ndays):
        y = top + 46 + k * row_h
        cy = y + row_h / 2
        day = datetime.fromisoformat(daily["time"][k])
        name = "Today" if k == 0 else day.strftime("%a")
        text(d, (M, cy), name, tf2 if k == 0 else df, BLACK, "lm")
        lab, kind = describe(daily["weather_code"][k])
        icon(d, kind, M + 102, cy, 34)
        text(d, (M + 136, cy), lab, font("Inter-Regular", 20), DARK, "lm")
        pop = daily["precipitation_probability_max"][k] or 0
        if pop >= 10:
            text(d, (bar_x0 - 70, cy), f"{round(pop)}%", font("Inter-Medium", 18), MID, "rm")
        lo, hi = daily["temperature_2m_min"][k], daily["temperature_2m_max"][k]
        text(d, (bar_x0 - 10, cy), deg(lo), df, MID, "rm")
        text(d, (bar_x1 + 10, cy), deg(hi), tf2, BLACK, "lm")

        def bx(t): return bar_x0 + (bar_x1 - bar_x0) * (t - wmin) / max(wmax - wmin, 1)
        d.rounded_rectangle(P(bar_x0, cy - 4, bar_x1, cy + 4), radius=4 * S, fill=PALE)
        d.rounded_rectangle(P(bx(lo), cy - 5, max(bx(hi), bx(lo) + 10), cy + 5), radius=5 * S, fill=DARK)
        if k < ndays - 1:
            d.line(P(M, y + row_h, W - M, y + row_h), fill=PALE, width=1 * S)

    text(d, (W / 2, H - 8), "Weather data: Open-Meteo.com", font("Inter-Regular", 14), LIGHT, "ms")

    small = img.resize((W, H), Image.LANCZOS)
    return small.point(lambda v: int(round(v / 17)) * 17)


def temp_chart(d, hourly, now, gx0, gx1, gy0, gy1, step=6, label_size=18):
    """Next-24 h temperature curve between gy0 (top of curve area) and gy1 (bottom); time labels below gy1."""
    tz = now.tzinfo
    times = [datetime.fromisoformat(t).replace(tzinfo=tz) for t in hourly["time"]]
    i0 = max(i for i, t in enumerate(times) if t <= now) if times[0] <= now else 0
    n = 25
    temps = hourly["temperature_2m"][i0:i0 + n]
    hrs = times[i0:i0 + n]
    tmin, tmax = min(temps), max(temps)
    span = max(tmax - tmin, 4); m_ = (tmax + tmin) / 2
    tmin, tmax = m_ - span / 2, m_ + span / 2
    gx = lambda i: gx0 + (gx1 - gx0) * i / (n - 1)
    gy = lambda t: gy1 - (gy1 - gy0) * (t - tmin) / (tmax - tmin)
    pts = [P(gx(i), gy(t)) for i, t in enumerate(temps)]
    d.polygon(pts + [P(gx(n - 1), gy1 + 10), P(gx(0), gy1 + 10)], fill=PALE)
    d.line(pts, fill=BLACK, width=4 * S, joint="curve")
    for i in range(0, n, step):
        x_, y_ = gx(i), gy(temps[i])
        d.ellipse(P(x_ - 5, y_ - 5, x_ + 5, y_ + 5), fill=BLACK)
        d.ellipse(P(x_ - 2.5, y_ - 2.5, x_ + 2.5, y_ + 2.5), fill=WHITE)
        text(d, (x_, y_ - 11), deg(temps[i]), font("Inter-SemiBold", label_size), BLACK, "ms")
        text(d, (x_, gy1 + 30), "Now" if i == 0 else hrs[i].strftime("%H:%M"),
             font("Inter-Medium", label_size - 3), DARK, "ms")


def render_landscape(data, now, events=None):
    """1024x758 landscape layout. events: None = no calendar; [] = calendar with nothing coming up."""
    LW, LH = 1024, 758
    img = Image.new("L", (LW * S, LH * S), WHITE)
    d = ImageDraw.Draw(img)
    cur, hourly, daily = data["current"], data["hourly"], data["daily"]
    cal = events is not None
    tz = now.tzinfo

    # Header
    text(d, (M - 10, 16), now.strftime("%A %-d %B"), font("Inter-SemiBold", 26))
    text(d, (LW / 2, 20), CFG["city"], font("Inter-Medium", 22), DARK, "ma")
    text(d, (LW - M + 10, 20), f"Updated {now.strftime('%H:%M')}", font("Inter-Medium", 20), MID, "ra")
    d.line(P(M - 10, 56, LW - M + 10, 56), fill=BLACK, width=2 * S)
    X0, X1 = M - 10, LW - M + 10          # content edges
    mid_x = 512

    # Current conditions (left)
    label, kind = describe(cur["weather_code"])
    icon(d, kind, X0 + 72, 132, 128, not cur.get("is_day", 1))
    tx = X0 + 150
    text(d, (tx - 4, 160), deg(cur["temperature_2m"]), font("InterDisplay-SemiBold", 100), BLACK, "ls")
    text(d, (tx, 172), label, font("Inter-SemiBold", 26))
    hi, lo = daily["temperature_2m_max"][0], daily["temperature_2m_min"][0]
    text(d, (tx, 208), f"Feels like {deg(cur['apparent_temperature'])}  ·  H {deg(hi)}  L {deg(lo)}",
         font("Inter-Regular", 20), DARK)

    # Stats box under current conditions
    y0, y1 = 248, 310
    sx1 = mid_x - 14
    d.rounded_rectangle(P(X0, y0, sx1, y1), radius=12 * S, outline=BLACK, width=2 * S)
    stats = [("HUMIDITY", f"{round(cur['relative_humidity_2m'])}%", ""),
             ("WIND", f"{round(cur['wind_speed_10m'])} km/h", compass(cur["wind_direction_10m"])),
             ("UV", f"{round(daily['uv_index_max'][0])}", uv_label(daily["uv_index_max"][0])),
             ("SUNRISE · SET", f"{daily['sunrise'][0][-5:]} {daily['sunset'][0][-5:]}", "")]
    widths = [90, 134, 104, 0]
    widths[3] = (sx1 - X0) - sum(widths[:3])
    x = X0
    for i, (lab, val, sub) in enumerate(stats):
        if i:
            d.line(P(x, y0 + 10, x, y1 - 10), fill=LIGHT, width=2 * S)
        text(d, (x + 12, y0 + 9), lab, font("Inter-SemiBold", 13), MID)
        vf = font("Inter-SemiBold", 21)
        text(d, (x + 12, y0 + 28), val, vf)
        if sub:
            text(d, (x + 12 + text_w(d, val, vf) + 5, y0 + 34), sub, font("Inter-Medium", 14), DARK)
        x += widths[i]

    # Right column: calendar, or a 24 h temperature chart when no calendar is set up
    rx0, rx1 = mid_x + 14, X1
    d.line(P(mid_x, 70, mid_x, 306), fill=PALE, width=2 * S)
    if cal:
        top = 66
        text(d, (rx0, top), "Calendar", font("Inter-SemiBold", 22))
        max_rows = 6
        more = max(0, len(events) - max_rows)
        note = "today & tomorrow" + (f"  ·  +{more} more" if more else "")
        text(d, (rx1, top + 4), note, font("Inter-Regular", 15), MID, "ra")
        d.line(P(rx0, top + 34, rx1, top + 34), fill=BLACK, width=2 * S)
        row_h = 34
        shown = events[:max_rows]
        if not shown:
            text(d, (rx0, top + 34 + row_h / 2 + 2), "Nothing on today or tomorrow", font("Inter-Regular", 20), MID, "lm")
        tf, nf, wf, lf = (font("Inter-SemiBold", 19), font("Inter-Medium", 20),
                          font("Inter-SemiBold", 13), font("Inter-Regular", 16))
        for k, ev in enumerate(shown):
            cy = top + 34 + row_h * k + row_h / 2 + 2
            is_tomorrow = ev["start"].date() > now.date()
            when = "All day" if ev["all_day"] else ev["start"].strftime("%H:%M")
            if not ev["all_day"] and ev["start"] <= now < ev["end"]:
                when = "Now"
            tag = "TMRW" if is_tomorrow else "TODAY"
            tw = text_w(d, tag, wf) + 10
            if is_tomorrow:
                d.rounded_rectangle(P(rx0, cy - 9, rx0 + tw, cy + 9), radius=4 * S, outline=DARK, width=1 * S)
                text(d, (rx0 + tw / 2, cy), tag, wf, DARK, "mm")
            else:
                d.rounded_rectangle(P(rx0, cy - 9, rx0 + tw, cy + 9), radius=4 * S, fill=BLACK)
                text(d, (rx0 + tw / 2, cy), tag, wf, WHITE, "mm")
            text(d, (rx0 + 62, cy), when, tf, BLACK, "lm")
            x0 = rx0 + 140
            loc = ev["location"]
            maxw = rx1 - x0
            title = fit(d, ev["title"], nf, maxw - (0 if not loc else min(text_w(d, loc, lf) + 14, 140)))
            text(d, (x0, cy), title, nf, BLACK, "lm")
            if loc:
                lx = x0 + text_w(d, title, nf) + 10
                text(d, (lx, cy + 1), fit(d, loc, lf, rx1 - lx), lf, MID, "lm")
            if k < len(shown) - 1:
                d.line(P(rx0, cy + row_h / 2 - 2, rx1, cy + row_h / 2 - 2), fill=PALE, width=1 * S)
        # Few events: use the spare space for the 24 h temperature curve
        used = max(len(shown), 1)
        if used <= 2:
            gtop = top + 34 + row_h * used + 10
            d.line(P(rx0, gtop - 4, rx1, gtop - 4), fill=LIGHT, width=1 * S)
            text(d, (rx0, gtop + 4), "Next 24 hours", font("Inter-SemiBold", 15), MID)
            temp_chart(d, hourly, now, rx0 + 14, rx1 - 14, gtop + 40, 270, step=6, label_size=16)
    else:
        text(d, (rx0, 66), "Next 24 hours", font("Inter-SemiBold", 22))
        temp_chart(d, hourly, now, rx0 + 14, rx1 - 14, 140, 256, step=6)

    # Hourly strip (every 3 h)
    top, bot = 326, 470
    d.rounded_rectangle(P(X0, top, X1, bot), radius=12 * S, outline=BLACK, width=2 * S)
    times = [datetime.fromisoformat(t).replace(tzinfo=tz) for t in hourly["time"]]
    i0 = max(i for i, t in enumerate(times) if t <= now) if times[0] <= now else 0
    cells = 8
    cw = (X1 - X0) / cells
    isday = hourly.get("is_day") or [1] * len(times)
    for c in range(cells):
        i = i0 + c * 3
        cx = X0 + cw * c + cw / 2
        if c:
            d.line(P(X0 + cw * c, top + 12, X0 + cw * c, bot - 12), fill=PALE, width=1 * S)
        t_lab = "Now" if c == 0 else times[i].strftime("%H:%M")
        text(d, (cx, top + 26), t_lab, font("Inter-SemiBold" if c == 0 else "Inter-Medium", 18),
             BLACK if c == 0 else DARK, "ms")
        _, k_ = describe(hourly["weather_code"][i])
        icon(d, k_, cx, top + 60, 44, not isday[i])
        text(d, (cx, top + 112), deg(hourly["temperature_2m"][i]), font("Inter-SemiBold", 25), BLACK, "ms")
        pop = hourly["precipitation_probability"][i] or 0
        text(d, (cx, top + 134), f"{round(pop)}%", font("Inter-Regular", 15), MID if pop < 30 else BLACK, "ms")

    # 7-day forecast as columns
    top = 484
    text(d, (X0, top), "7-day forecast", font("Inter-SemiBold", 22))
    text(d, (X1, top + 4), "high / low · chance of rain", font("Inter-Regular", 15), MID, "ra")
    d.line(P(X0, top + 34, X1, top + 34), fill=BLACK, width=2 * S)
    cw = (X1 - X0) / 7
    for k in range(7):
        cx = X0 + cw * k + cw / 2
        if k:
            d.line(P(X0 + cw * k, top + 46, X0 + cw * k, 736), fill=PALE, width=1 * S)
        day = datetime.fromisoformat(daily["time"][k])
        text(d, (cx, top + 64), "Today" if k == 0 else day.strftime("%a"),
             font("Inter-Bold" if k == 0 else "Inter-SemiBold", 22), BLACK, "ms")
        text(d, (cx, top + 84), day.strftime("%-d %b"), font("Inter-Regular", 14), MID, "ms")
        lab, k_ = describe(daily["weather_code"][k])
        icon(d, k_, cx, top + 126, 56)
        text(d, (cx, top + 186), deg(daily["temperature_2m_max"][k]), font("Inter-SemiBold", 28), BLACK, "ms")
        text(d, (cx, top + 214), deg(daily["temperature_2m_min"][k]), font("Inter-Regular", 22), MID, "ms")
        pop = daily["precipitation_probability_max"][k] or 0
        text(d, (cx, top + 240), f"{round(pop)}%" if pop >= 10 else "–", font("Inter-Regular", 15),
             MID if pop < 30 else BLACK, "ms")

    text(d, (LW / 2, LH - 6), "Weather data: Open-Meteo.com", font("Inter-Regular", 12), LIGHT, "ms")
    small = img.resize((LW, LH), Image.LANCZOS).point(lambda v: int(round(v / 17)) * 17)
    rot = int(CFG.get("rotate", 90)) % 360
    # Rotate so the 1024x758 picture fills the Kindle's portrait 758x1024 screen.
    return small.rotate(rot, expand=True) if rot else small


def render(data, now, events=None):
    if CFG.get("layout", "portrait") == "landscape":
        return render_landscape(data, now, events)
    return render_portrait(data, now, events)


def main():
    use_sample = "--sample" in sys.argv
    tz = ZoneInfo(CFG["timezone"])
    now = datetime.now(tz)
    data = sample() if use_sample else fetch()
    events = None
    if use_sample and "--calendar" in sys.argv:
        events = sample_events(now)
    elif not use_sample:
        try:
            events = fetch_calendar(now)
        except Exception as e:      # never let a calendar hiccup blank the whole dashboard
            print("calendar error:", type(e).__name__, file=sys.stderr)
            events = []
    sub = os.environ.get("DASH_PATH", "").strip().strip("/")
    base = os.environ.get("PAGES_URL", "").rstrip("/")
    stamp = now.strftime("%Y%m%d-%H%M")
    OUT.mkdir(exist_ok=True)
    (OUT / ".nojekyll").write_text("")
    (OUT / "robots.txt").write_text("User-agent: *\nDisallow: /\n")

    if sub:
        # Private copy (with calendar) under the hidden folder ...
        publish(render(data, now, events), OUT / sub, f"{base}/{sub}", stamp)
        # ... and a weather-only copy at the public root, never with calendar events.
        publish(render(data, now, None), OUT, base, stamp)
        print("published root (weather only) and hidden folder (path not printed)")
    else:
        # No hidden folder configured: never put calendar events at the public address.
        publish(render(data, now, None), OUT, base, stamp)
        if events:
            print("calendar skipped: set DASH_PATH to publish it privately", file=sys.stderr)
        print("published root")


def publish(img, out, base, stamp):
    (out / "api").mkdir(parents=True, exist_ok=True)
    name = f"screen-{stamp}"
    img.save(out / f"{name}.png")
    img.save(out / "latest.png")
    payload = {"image_url": f"{base}/{name}.png", "filename": name,
               "refresh_rate": CFG.get("refresh_seconds", 1800)}
    (out / "api" / "display").write_text(json.dumps(payload))
    (out / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><meta name=robots content=noindex><title>Kindle dashboard</title>"
        "<body style='margin:0;background:#888;display:grid;place-items:center;min-height:100vh'>"
        f"<img src='{name}.png' width=758 height=1024 style='box-shadow:0 4px 20px #0006'></body>"
    )


if __name__ == "__main__":
    main()
