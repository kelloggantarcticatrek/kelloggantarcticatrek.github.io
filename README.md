# MV Ushuaia live tracker

A live page for the Kellogg Antarctica Trek (10 to 19 December 2026): where the MV Ushuaia is, what the sea is like on board, and the forecast for the rest of the voyage, in plain language.

**Live site:** https://kelloggantarcticatrek.github.io/
**Trek home page:** https://kelloggantarcticatrek.world/

## What the page shows

- A one-line summary, plus waves, wind, temperature and expected arrival.
- **Waves:** a wave-forecast map with the ship, its real track and planned route. Drag the slider or press Play to run the week.
- **Wind, Gusts, Rain, Temp:** live Windy maps with a pin at the ship.
- **Ship:** the ship's track with its position at noon each day and its previous voyage.
- **The ride ahead:** wave height and wind where the ship is expected to be at each hour.
- **Day strip:** one tile per day of the voyage.
- A Basic / Advanced switch. Basic shows the summary, the map and the day strip; Advanced adds the forecast chart, the to-scale drawing and the tips. Basic is the default.
- Light and dark themes (light by default) and a units switch. Both are remembered in the browser.

## How it works

**The trek ended on 19 December 2026.** The page now shows the saved final state (`final.json`, the ship's track for the whole trek) and nothing runs on a schedule. Delete `final.json` to bring the live behaviour below back.

During the trek, `update.py` ran on GitHub Actions. Each run:

1. Reads the ship's position, speed and track from [CruiseMapper](https://www.cruisemapper.com/?imo=6901907).
2. Pulls wave and weather forecasts from [Open-Meteo](https://open-meteo.com/) for a grid over the Drake Passage (at most once every 3 hours).
3. Works out where the ship should be at each forecast time and samples the forecast there.
4. Writes `site/data.json` and a self-contained `site/index.html`, which are published to GitHub Pages.

The open page also re-reads `data.json` every 5 minutes, so it stays current without a reload.

The same code is also pushed to [`tracker-data`](https://github.com/kelloggantarcticatrek/tracker-data) and to [`chahatdeep/mv-ushuaia-data`](https://github.com/chahatdeep/mv-ushuaia-data). Each runs the same schedule and publishes its own copy of `data.json`. The page reads all three copies and uses the newest, so the site keeps updating if one repo's schedule stalls. GitHub's scheduler did not start for any of these repos, so in `tracker-data` each run ends by waiting about nine minutes and then starting the next one itself. That hand-off step stops on its own after 20 December 2026 and should be removed once scheduled runs work.

## Files

| File | Purpose |
| --- | --- |
| `update.py` | Fetches the data and builds the site. Standard-library Python only. |
| `page.html` | The page template (HTML, CSS and JavaScript in one file). |
| `coast.json` | Coastline for the map, cut from Natural Earth by `build_coast.py`. |
| `assets/` | Files copied into the site as they are (logo). |
| `.github/workflows/update.yml` | The 10-minute schedule and the Pages deploy. |

## Run it locally

```
python update.py
python -m http.server 8765 --directory site
```

Then open http://localhost:8765.

## Changing the voyage

The dates, planned stops and day labels are in `PLAN` and `DAYS` at the top of `update.py`.

## Things to know

- Far from land the ship's public position can lag by hours. The page shows when the data was last read.
- The stops after landfall follow the usual pattern for this voyage, not a confirmed plan. The captain sets the real one around ice and weather.
- The ride grades (calm to very rough) are a rule of thumb for an 85 m ship.
- This is a guide for passengers and families, not a navigation or safety tool.

## Credits

Ship data: CruiseMapper. Forecasts: Open-Meteo. Weather maps: Windy. Coastline: Natural Earth.
