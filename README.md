# Kindle dashboard

A weather dashboard for a jailbroken Kindle Paperwhite 2 (758×1024, 16 greys).

Every 30 minutes GitHub Actions runs `render.py`, which pulls the forecast from
[Open-Meteo](https://open-meteo.com) (free, no key), draws a PNG and publishes it
with GitHub Pages. The Kindle shows it using the
[TRMNL KOReader plugin](https://github.com/usetrmnl/trmnl-koreader), pointed at
this site instead of TRMNL's servers, so it costs nothing.

- Preview: https://heckerisbelu.github.io/kindle-dashboard/
- Plugin endpoint: https://heckerisbelu.github.io/kindle-dashboard/api/display

## Change the city

Edit `config.json` (city name, latitude, longitude, timezone) and commit. The
workflow runs on every push, so the new city appears within a couple of minutes.

## Refresh now

Actions tab → **Update dashboard** → **Run workflow**.

## Preview locally

```
pip install -r requirements.txt
python render.py --sample   # offline sample data
```

Fonts: Inter (SIL Open Font License, see `fonts/OFL.txt`).
