# Kindle dashboard

A weather dashboard for a jailbroken Kindle Paperwhite 2 (758×1024, 16 greys).

Every 30 minutes GitHub Actions runs `render.py`, which pulls the forecast from
[Open-Meteo](https://open-meteo.com) (free, no key), draws a PNG and publishes it
with GitHub Pages. The Kindle shows it using the
[TRMNL KOReader plugin](https://github.com/usetrmnl/trmnl-koreader), pointed at
this site instead of TRMNL's servers, so it costs nothing.

The site is published under a hidden folder name (the `DASH_PATH` secret), so the
dashboard and calendar aren't at a guessable address. The Kindle's TRMNL plugin
base URL is `https://heckerisbelu.github.io/kindle-dashboard/<DASH_PATH>`.

## Secrets (Settings → Secrets and variables → Actions)

| Secret | What it is |
| --- | --- |
| `CALENDAR_ICS_URL` | Google Calendar → Settings → your calendar → *Secret address in iCal format* |
| `DASH_PATH` | long random folder name for the hidden address |

Both are optional: without `CALENDAR_ICS_URL` the calendar section is hidden and
the forecast shows 7 days. Calendar events are only ever published under `DASH_PATH`; the root always gets a weather-only copy.

## Layout

`config.json` → `"layout": "landscape"` (1024×758, turn the Kindle on its side) or
`"portrait"`. In landscape the picture is pre-rotated by `"rotate"` degrees so it
fills the portrait screen: `90` = turn the Kindle clockwise (power button on the
left), `270` = anticlockwise (power button on the right).

## Change the city

Edit `config.json` (city name, latitude, longitude, timezone) and commit. The
workflow runs on every push, so the new city appears within a couple of minutes.

## Refresh now

Actions tab → **Update dashboard** → **Run workflow**.

## Preview locally

```
pip install -r requirements.txt
python render.py --sample              # offline sample data
DASH_PATH=preview python render.py --sample --calendar   # calendar version in public/preview/
```

Fonts: Inter (SIL Open Font License, see `fonts/OFL.txt`).
