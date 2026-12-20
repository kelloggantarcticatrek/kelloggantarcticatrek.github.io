"""Refresh the MV Ushuaia voyage page.

Pulls the ship's position and track from CruiseMapper and the wave / wind
forecast from Open-Meteo, works out where the ship will be for each forecast
step, and writes site/data.json plus a self-contained site/index.html.

Standard library only.  Run:  python update.py
"""
import json, math, re, sys, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
SITE = ROOT / "site"
STATE = ROOT / "state"
UTC = timezone.utc

# ---------------------------------------------------------------- voyage
IMO, MMSI = 6901907, 671188100
SHIP_TZ = -3                      # the ship keeps Ushuaia time
USHUAIA = (-54.81, -68.30)


def local(mo, d, h, mi=0):
    """Ship-time wall clock in December 2026 -> UTC datetime."""
    return datetime(2026, mo, d, h, mi, tzinfo=UTC) - timedelta(hours=SHIP_TZ)


# Planned route. Only the dates are fixed; the Antarctic stops are the usual
# pattern for this ship and the captain changes them for ice and weather.
PLAN = [
    # time,               lat,     lon,    name,                  phase that FOLLOWS this node
    (local(12, 10, 18),  -54.81, -68.30, "Ushuaia",              "beagle"),
    (local(12, 10, 23),  -55.12, -66.45, "Beagle Channel exit",  "drake_s"),
    (local(12, 12, 16),  -62.25, -59.00, "South Shetland Islands", "antarctica"),
    (local(12, 13, 21),  -62.45, -59.75, "South Shetland Islands", "antarctica"),
    (local(12, 14, 7),   -64.25, -61.95, "Gerlache Strait",      "antarctica"),
    (local(12, 14, 21),  -64.60, -62.55, "Gerlache Strait",      "antarctica"),
    (local(12, 15, 8),   -64.85, -62.90, "Paradise Bay",         "antarctica"),
    (local(12, 15, 22),  -64.70, -62.70, "Paradise Bay",         "antarctica"),
    (local(12, 16, 11),  -62.98, -60.56, "Deception Island",     "antarctica"),
    (local(12, 16, 20),  -62.60, -60.20, "South Shetland Islands", "drake_n"),
    (local(12, 18, 17),  -55.12, -66.45, "Beagle Channel entrance", "beagle"),
    (local(12, 19, 7),   -54.81, -68.30, "Ushuaia",              "port"),
]
LANDFALL_IDX = 2
DAYS = [  # ship-time calendar days
    (10, "Ushuaia", "Board and sail down the Beagle Channel"),
    (11, "Drake Passage", "Open ocean, heading south"),
    (12, "Drake Passage", "Open ocean, first icebergs, landfall late in the day"),
    (13, "South Shetland Islands", "First landings"),
    (14, "Antarctic Peninsula", "Gerlache Strait"),
    (15, "Antarctic Peninsula", "Paradise Bay area"),
    (16, "South Shetland Islands", "Last landing, then turn north"),
    (17, "Drake Passage", "Open ocean, heading north"),
    (18, "Drake Passage", "Open ocean, Beagle Channel by evening"),
    (19, "Ushuaia", "Dock in the morning"),
]

# Forecast grid covering Tierra del Fuego to the Antarctic Peninsula
G_LONS = [-84 + 2 * i for i in range(22)]          # -84 .. -42
G_LATS = [-54 - 1 * i for i in range(13)]          # -54 .. -66
FORECAST_MAX_AGE_H = 3
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"


# ---------------------------------------------------------------- helpers
def get(url, headers=None, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa
            last = e
            time.sleep(3 * (i + 1))
    raise last


def nm(a, b):
    """Great-circle distance in nautical miles between (lat, lon) pairs."""
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 3440.065 * 2 * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def lerp(a, b, f):
    return a + (b - a) * f


def load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


# ---------------------------------------------------------------- destination
# The ship broadcasts where it is heading as a short free-text name. Known landing sites, by a word in that name.
SITES = [
    ("MEDIALUNA", "Half Moon Island", -62.595, -59.900), ("HALFMOON", "Half Moon Island", -62.595, -59.900),
    ("YANKEE", "Yankee Harbour", -62.530, -59.780), ("AITCHO", "Aitcho Islands", -62.400, -59.780),
    ("BARRIENTOS", "Aitcho Islands", -62.400, -59.780), ("HANNAH", "Hannah Point", -62.650, -60.610),
    ("WALKER", "Walker Bay", -62.640, -60.700), ("POINTWILD", "Point Wild, Elephant Island", -61.100, -54.870),
    ("ELEPHANT", "Elephant Island", -61.100, -55.100),
    ("TELEFON", "Telefon Bay, Deception Island", -62.930, -60.670), ("WHALERS", "Whalers Bay, Deception Island", -62.980, -60.560),
    ("BALLENEROS", "Whalers Bay, Deception Island", -62.980, -60.560), ("PENDULUM", "Pendulum Cove, Deception Island", -62.940, -60.600),
    ("DECEP", "Deception Island", -62.980, -60.560), ("MIKKELSEN", "Mikkelsen Harbour", -63.900, -60.780),
    ("CIERVA", "Cierva Cove", -64.150, -60.950), ("PORTAL", "Portal Point", -64.500, -61.770),
    ("FOYN", "Foyn Harbour", -64.540, -62.000), ("ENTERPRISE", "Enterprise Island", -64.540, -62.000),
    ("WILHELMINA", "Wilhelmina Bay", -64.630, -62.170), ("GUILLERMINA", "Wilhelmina Bay", -64.630, -62.170),
    ("ORNE", "Orne Harbour", -64.630, -62.550), ("CUVERVILLE", "Cuverville Island", -64.680, -62.630),
    ("DANCO", "Danco Island", -64.730, -62.600), ("NEKO", "Neko Harbour", -64.840, -62.530),
    ("PARADISE", "Paradise Bay", -64.890, -62.870), ("PARAISO", "Paradise Bay", -64.890, -62.870),
    ("BROWNBLUFF", "Brown Bluff", -63.530, -56.870), ("BROWN", "Brown Station, Paradise Bay", -64.895, -62.870),
    ("WATERBOAT", "Waterboat Point", -64.820, -62.860), ("VIDELA", "Waterboat Point", -64.820, -62.860),
    ("LOCKROY", "Port Lockroy", -64.825, -63.490), ("JOUGLA", "Jougla Point", -64.830, -63.490),
    ("DAMOY", "Damoy Point", -64.820, -63.510), ("DORIAN", "Dorian Bay", -64.820, -63.500),
    ("MELCHIOR", "Melchior Islands", -64.320, -62.970), ("LEMAIRE", "Lemaire Channel", -65.080, -63.950),
    ("PLENEAU", "Pleneau Island", -65.100, -64.050), ("PETERMANN", "Petermann Island", -65.170, -64.140),
    ("VERNADSKY", "Vernadsky Station", -65.250, -64.260), ("GERLACHE", "Gerlache Strait", -64.500, -62.300),
    ("ERRERA", "Errera Channel", -64.700, -62.600), ("NEUMAYER", "Neumayer Channel", -64.780, -63.400),
    ("PALAVER", "Palaver Point, Two Hummock Island", -64.150, -61.770), ("HUMMOCK", "Two Hummock Island", -64.130, -61.700),
    ("HYDRURGA", "Hydrurga Rocks", -64.140, -61.620), ("SPERT", "Spert Island", -63.850, -60.950),
    ("TRINITY", "Trinity Island", -63.800, -60.700), ("TRINIDAD", "Trinity Island", -63.800, -60.700),
    ("CHARLOTTE", "Charlotte Bay", -64.550, -61.650), ("GRAHAM", "Graham Passage", -64.400, -61.500),
    ("GEORGES", "Georges Point", -64.670, -62.670), ("USEFUL", "Useful Island", -64.720, -62.870),
    ("ANDVORD", "Andvord Bay", -64.830, -62.650), ("SKONTORP", "Skontorp Cove, Paradise Bay", -64.900, -62.870),
    ("DALLMANN", "Dallmann Bay", -64.330, -62.900), ("FOURNIER", "Fournier Bay", -64.520, -63.100),
    ("CHARCOT", "Port Charcot, Booth Island", -65.060, -64.030), ("BOOTH", "Booth Island", -65.060, -64.030),
    ("YALOUR", "Yalour Islands", -65.230, -64.170),
    ("ASTROLABE", "Astrolabe Island", -63.280, -58.670), ("GOURDIN", "Gourdin Island", -63.200, -57.300),
    ("ESPERANZA", "Hope Bay", -63.400, -57.000), ("HOPEBAY", "Hope Bay", -63.400, -57.000),
    ("PAULET", "Paulet Island", -63.580, -55.780), ("DEVIL", "Devil Island", -63.800, -57.280),
    ("ANTARCTICSOUND", "Antarctic Sound", -63.330, -56.750),
    ("BAILY", "Baily Head, Deception Island", -62.970, -60.500),
    ("ROBERT", "Robert Point", -62.470, -59.380), ("FORTPOINT", "Fort Point, Greenwich Island", -62.550, -59.580),
    ("GREENWICH", "Greenwich Island", -62.500, -59.780), ("LIVINGSTON", "Livingston Island", -62.600, -60.500),
    ("PENGUIN", "Penguin Island", -62.100, -57.930), ("TURRET", "Turret Point", -62.080, -57.920),
    ("ARCTOWSKI", "Arctowski Station, Admiralty Bay", -62.160, -58.470), ("ADMIRALTY", "Admiralty Bay", -62.170, -58.420),
    ("ALMIRANTAZGO", "Admiralty Bay", -62.170, -58.420),
    ("POTTER", "Potter Cove", -62.240, -58.670), ("CARLINI", "Carlini Station, Potter Cove", -62.240, -58.670),
    ("JUBANY", "Carlini Station, Potter Cove", -62.240, -58.670),
    ("FREI", "Frei Station, Maxwell Bay", -62.200, -58.930), ("FILDES", "Fildes Bay (Maxwell Bay)", -62.200, -58.930),
    ("MAXWELL", "Maxwell Bay", -62.200, -58.930), ("KINGGEORGE", "King George Island", -62.200, -58.900),
    ("REYJORGE", "King George Island", -62.200, -58.900),
    ("USHUAIA", "Ushuaia", -54.810, -68.300), ("USH", "Ushuaia", -54.810, -68.300),
]


def reported_dest(ship, now, speed):
    """Where the ship says it is going: name, position when the place is known, and an arrival time."""
    raw = (ship.get("destination") or "").strip()
    key = re.sub(r"[^A-Z]", "", raw.upper())
    if len(key) < 3:
        return None
    site = next((x for x in SITES if x[0] in key), None)
    out = {"raw": raw, "name": site[1] if site else raw.title(), "lat": None, "lon": None, "eta": None, "est": False}
    if site:
        out["lat"], out["lon"] = site[2], site[3]
        dist = nm((ship["lat"], ship["lon"]), site[2:4])
        out["nm"] = round(dist, 1)
        out["eta"] = int((now + timedelta(hours=dist / speed)).timestamp())
        out["est"] = True
    else:
        m = re.match(r"([A-Za-z]+) (\d+), (\d+):(\d+)", ship.get("eta_reported") or "")
        if m:
            try:
                t = datetime.strptime(f"{now.year} {m.group(1)} {m.group(2)} {m.group(3)}:{m.group(4)}", "%Y %B %d %H:%M").replace(tzinfo=UTC)
                out["eta"] = int(t.timestamp())
            except ValueError:
                pass
    return out


def dest_weather(dest, eta_text, now):
    """Open-Meteo forecast at the reported destination for the hour of the arrival time CruiseMapper shows.
    The arrival text carries no time zone; it is read as UTC, the zone ships broadcast it in."""
    m = re.match(r"([A-Za-z]+) (\d+), (\d+):(\d+)", eta_text or "")
    if not m or not dest or dest.get("lat") is None:
        return None
    try:
        t = datetime.strptime(f"{now.year} {m.group(1)} {m.group(2)} {m.group(3)}:{m.group(4)}", "%Y %B %d %H:%M").replace(tzinfo=UTC)
    except ValueError:
        return None
    key = f"{dest['lat']},{dest['lon']},{eta_text}"
    cache_p = STATE / "destwx.json"
    cache = load(cache_p, None)
    if cache and cache.get("key") == key and (now - datetime.fromisoformat(cache["fetched"])).total_seconds() < FORECAST_MAX_AGE_H * 3600:
        return cache["wx"]
    hour = t.strftime("%Y-%m-%dT%H:00")
    q = {"latitude": dest["lat"], "longitude": dest["lon"], "forecast_days": 8, "past_days": 2, "timezone": "GMT"}
    try:
        wx = json.loads(get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(
            {**q, "hourly": "temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation", "wind_speed_unit": "kn"}, safe=",")))["hourly"]
        i = wx["time"].index(hour)
        out = {"t": int(t.timestamp()), "temp_c": wx["temperature_2m"][i], "wind_kn": wx["wind_speed_10m"][i],
               "gust_kn": wx["wind_gusts_10m"][i], "precip_mm": wx["precipitation"][i], "wave_m": None}
    except Exception as e:
        print("destination forecast failed:", e, file=sys.stderr)
        return cache["wx"] if cache and cache.get("key") == key else None
    try:
        mar = json.loads(get("https://marine-api.open-meteo.com/v1/marine?" + urllib.parse.urlencode(
            {**q, "hourly": "wave_height"}, safe=",")))["hourly"]
        out["wave_m"] = mar["wave_height"][mar["time"].index(hour)]
    except Exception as e:
        print("destination wave forecast failed:", e, file=sys.stderr)
    STATE.mkdir(exist_ok=True)
    cache_p.write_text(json.dumps({"key": key, "fetched": now.isoformat(timespec="seconds"), "wx": out}), encoding="utf-8")
    return out


# ---------------------------------------------------------------- ship
def fetch_ship(now):
    page = get(f"https://www.cruisemapper.com/?imo={IMO}")
    m = re.search(r'"map":\{"lat":(-?[\d.]+),"lon":(-?[\d.]+)', page)
    if not m:
        raise RuntimeError("CruiseMapper page did not contain a position")
    lat, lon = float(m.group(1)), float(m.group(2))
    sp = re.search(r"([\d.]+)\s*kn\s*/\s*[\d.]+\s*km/h", page)
    speed = float(sp.group(1)) if sp else None

    raw = get(f"https://www.cruisemapper.com/map/ship.json?imo={IMO}&mmsi={MMSI}&zoom=6",
              {"X-Requested-With": "XMLHttpRequest",
               "Referer": f"https://www.cruisemapper.com/?imo={IMO}"})
    j = json.loads(raw)
    w = j.get("weather") or {}

    def num(pat, s):
        mm = re.search(pat, s or "")
        return float(mm.group(1)) if mm else None

    wind_s = w.get("wind", "")
    ship = {
        "lat": lat, "lon": lon, "speed_kn": speed,
        "destination": (j.get("destination") or "").strip(),
        "eta_reported": (j.get("eta") or "").strip(),
        "obs_wave_m": num(r"Waves height:\s*([\d.]+)\s*m", w.get("wave", "")),
        "obs_wind_ms": num(r"Wind:\s*[\d.]+°/\s*([\d.]+)\s*m/s", wind_s),
        "obs_wind_dir": num(r"Wind:\s*([\d.]+)°", wind_s),
        "obs_gust_ms": num(r"Gust:\s*([\d.]+)\s*m/s", wind_s),
        "obs_temp_c": num(r"(-?[\d.]+)\s*°C", re.sub(r"<img[^>]*>", "", w.get("temperature", ""))),
        "fetched": now.isoformat(timespec="seconds"),
    }

    # --- track: day labels are stamped in the tracker's server time (UTC+2)
    pts = []
    for p in j.get("track") or []:
        t = None
        lab = (p.get("label") or "").strip()
        if lab:
            try:
                dt = datetime.strptime(f"{lab} {now.year}", "%d %b %H:%M %Y").replace(tzinfo=UTC)
                dt -= timedelta(hours=2)
                if dt > now + timedelta(days=30):
                    dt = dt.replace(year=now.year - 1)
                t = dt
            except ValueError:
                pass
        pts.append([float(p["lat"]), float(p["lon"]), t])
    if pts and nm(pts[-1][:2], (lat, lon)) > 0.3:
        pts.append([lat, lon, None])
    if pts:
        pts[-1][2] = now
    # fill times between stamped points in proportion to distance sailed
    stamped = [i for i, p in enumerate(pts) if p[2]]
    for a, b in zip(stamped, stamped[1:]):
        if pts[b][2] <= pts[a][2]:
            continue
        seg = [nm(pts[i][:2], pts[i + 1][:2]) for i in range(a, b)]
        tot = sum(seg) or 1
        acc = 0
        for k, i in enumerate(range(a + 1, b)):
            acc += seg[k]
            pts[i][2] = pts[a][2] + (pts[b][2] - pts[a][2]) * (acc / tot)
    # this voyage = everything after the ship last sat at Ushuaia
    start = 0
    for i, p in enumerate(pts):
        if nm(p[:2], USHUAIA) < 6:
            start = i
    cur = pts[start:]
    prev = pts[:start]
    return ship, cur, prev


def thin(pts, min_nm):
    out = []
    for p in pts:
        if not out or nm(out[-1][:2], p[:2]) >= min_nm:
            out.append(p)
    if pts and out[-1] is not pts[-1]:
        out.append(pts[-1])
    return out


# ---------------------------------------------------------------- forecast
MARINE_VARS = ["wave_height", "wave_direction", "wave_period",
               "swell_wave_height", "swell_wave_period", "wind_wave_height"]
WX_VARS = ["wind_speed_10m", "wind_gusts_10m", "wind_direction_10m", "temperature_2m",
           "apparent_temperature", "weather_code", "visibility", "precipitation", "cloud_cover"]


def fetch_forecast(now):
    cache_p = STATE / "forecast.json"
    cache = load(cache_p, None)
    if cache and (now - datetime.fromisoformat(cache["fetched"])).total_seconds() < FORECAST_MAX_AGE_H * 3600:
        return cache
    nodes = [(la, lo) for la in G_LATS for lo in G_LONS]
    q = {
        "latitude": ",".join(str(n[0]) for n in nodes),
        "longitude": ",".join(str(n[1]) for n in nodes),
        "forecast_days": 8, "past_days": 2,
        "temporal_resolution": "hourly_3", "timezone": "GMT",
    }
    try:
        mar = json.loads(get("https://marine-api.open-meteo.com/v1/marine?" + urllib.parse.urlencode(
            {**q, "hourly": ",".join(MARINE_VARS)}, safe=",")))
        wx = json.loads(get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(
            {**q, "hourly": ",".join(WX_VARS), "wind_speed_unit": "kn"}, safe=",")))
    except Exception as e:
        if cache:
            print("forecast fetch failed, keeping the cached one:", e, file=sys.stderr)
            return cache
        raise
    times = mar[0]["hourly"]["time"]
    wx_times = wx[0]["hourly"]["time"]
    n = min(len(times), len(wx_times))
    out = {"fetched": now.isoformat(timespec="seconds"), "times": times[:n], "vars": {}}
    for v in MARINE_VARS:
        out["vars"][v] = [mar[i]["hourly"][v][:n] for i in range(len(nodes))]
    for v in WX_VARS:
        out["vars"][v] = [wx[i]["hourly"][v][:n] for i in range(len(nodes))]
    STATE.mkdir(exist_ok=True)
    cache_p.write_text(json.dumps(out), encoding="utf-8")
    return out


def sample(fc, var, ti, lat, lon, circular=False, nearest=False):
    """Value of var at (lat, lon): distance-weighted over the nearest grid nodes that have data."""
    cands = []
    for r, la in enumerate(G_LATS):
        for c, lo in enumerate(G_LONS):
            v = fc["vars"][var][r * len(G_LONS) + c][ti]
            if v is None:
                continue
            d = math.hypot(la - lat, (lo - lon) * 0.5)
            cands.append((d, v))
    if not cands:
        return None
    cands.sort()
    if circular or nearest:
        return cands[0][1]
    near = cands[:4]
    if near[0][0] < 1e-6:
        return near[0][1]
    ws = [1 / (d * d) for d, _ in near]
    return sum(w * v for w, (_, v) in zip(ws, near)) / sum(ws)


# ---------------------------------------------------------------- plan
def build_future(now, ship, speed, dest=None):
    """Nodes (time, lat, lon, name, phase) from the ship's real position onward."""
    here = (ship["lat"], ship["lon"])
    plan = [list(p) for p in PLAN]
    eta = None
    # still on the way south: replace the scheduled landfall time with a computed one
    if now < plan[LANDFALL_IDX][0] + timedelta(hours=12) and here[0] > -62.0:
        dist = nm(here, plan[LANDFALL_IDX][1:3])
        eta = now + timedelta(hours=dist / speed)
        plan[LANDFALL_IDX][0] = eta
        plan = [p for i, p in enumerate(plan) if i >= LANDFALL_IDX or p[0] > now]
        plan = [p for p in plan if p[0] >= eta or plan.index(p) < 1] if False else plan
    nxt = [p for p in plan if p[0] > now + timedelta(minutes=20)]
    # the ship says where it is going: aim the route there instead of at the assumed stop
    if dest and dest.get("lat") is not None and nxt and nm((dest["lat"], dest["lon"]), nxt[0][1:3]) < 250:
        t = datetime.fromtimestamp(dest["eta"], UTC)
        first = [max(t, now + timedelta(minutes=5)), dest["lat"], dest["lon"], dest["name"], nxt[0][4]]
        hold = [[nxt[0][0], dest["lat"], dest["lon"], dest["name"], nxt[0][4]]] if nxt[0][0] > first[0] + timedelta(minutes=30) else []
        nxt = [first] + hold + [p for p in nxt[1:] if p[0] > first[0] + timedelta(minutes=30)]
    # phase now = phase following the last node already passed
    passed = [p for p in PLAN if p[0] <= now]
    phase_now = passed[-1][4] if passed else "port"
    if eta and here[0] > -62.0 and nm(here, USHUAIA) > 90:
        phase_now = "drake_s"
    nodes = [[now, here[0], here[1], "Ship now", phase_now]] + nxt
    return nodes, eta, phase_now


def pos_on(nodes, t):
    if t <= nodes[0][0]:
        return nodes[0][1], nodes[0][2], nodes[0][4], nodes[0][3]
    for a, b in zip(nodes, nodes[1:]):
        if a[0] <= t <= b[0]:
            f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
            return lerp(a[1], b[1], f), lerp(a[2], b[2], f), a[4], (b[3] if f > 0.5 else a[3])
    n = nodes[-1]
    return n[1], n[2], n[4], n[3]


def pos_on_track(track, t):
    timed = [p for p in track if p[2]]
    if not timed or t < timed[0][2] or t > timed[-1][2]:
        return None
    for a, b in zip(timed, timed[1:]):
        if a[2] <= t <= b[2]:
            f = (t - a[2]) / (b[2] - a[2]) if b[2] > a[2] else 0
            return lerp(a[0], b[0], f), lerp(a[1], b[1], f)
    return timed[-1][0], timed[-1][1]


def phase_at(t):
    passed = [p for p in PLAN if p[0] <= t]
    return passed[-1][4] if passed else "port"


# ---------------------------------------------------------------- main
def publish(payload):
    SITE.mkdir(exist_ok=True)
    (SITE / "data.json").write_text(payload, encoding="utf-8")
    tpl = (ROOT / "page.html").read_text(encoding="utf-8")
    coast = (ROOT / "coast.json").read_text(encoding="utf-8")
    html = tpl.replace("/*__COAST__*/null", coast).replace("/*__DATA__*/null", payload.replace("</", "<\\/"))
    (SITE / "index.html").write_text(html, encoding="utf-8")
    for f in (ROOT / "assets").glob("*"):
        (SITE / f.name).write_bytes(f.read_bytes())


def main():
    # The trek is over: final.json holds the last state of the voyage. Publish it as is and fetch nothing,
    # because the ship has since left on other cruises.
    final = ROOT / "final.json"
    if final.exists():
        publish(final.read_text(encoding="utf-8").strip())
        print("trek ended; published final.json")
        return
    now = datetime.now(UTC).replace(microsecond=0)
    STATE.mkdir(exist_ok=True)
    SITE.mkdir(exist_ok=True)
    prev_data = load(SITE / "data.json", None)

    ship_error = None
    try:
        ship, cur, prev = fetch_ship(now)
        (STATE / "ship_last.json").write_text(json.dumps(
            {"ship": ship, "cur": [[p[0], p[1], p[2].isoformat() if p[2] else None] for p in cur],
             "prev": [[p[0], p[1], None] for p in prev]}), encoding="utf-8")
    except Exception as e:
        ship_error = str(e)
        last = load(STATE / "ship_last.json", None)
        if not last:
            raise
        print("ship fetch failed, using the last good fix:", e, file=sys.stderr)
        ship = last["ship"]
        cur = [[p[0], p[1], datetime.fromisoformat(p[2]) if p[2] else None] for p in last["cur"]]
        prev = [[p[0], p[1], None] for p in last["prev"]]
    fix_time = datetime.fromisoformat(ship["fetched"])

    # speed made good over the last ~6 h of track, as a cross-check on the reported speed
    timed = [p for p in cur if p[2]]
    avg = None
    if len(timed) > 2:
        back = [p for p in timed if (timed[-1][2] - p[2]).total_seconds() >= 6 * 3600]
        a = back[-1] if back else timed[0]
        hrs = (timed[-1][2] - a[2]).total_seconds() / 3600
        if hrs > 1:
            seg = [p for p in timed if p[2] >= a[2]]
            avg = sum(nm(x[:2], y[:2]) for x, y in zip(seg, seg[1:])) / hrs
    speed = ship.get("speed_kn") or avg or 11.5
    if speed < 6 or speed > 16:
        speed = avg if avg and 6 <= avg <= 16 else 11.5
    ship["speed_avg_kn"] = round(avg, 1) if avg else None

    ship["dest"] = reported_dest(ship, fix_time, speed)
    if ship["dest"]:
        ship["dest"]["wx"] = dest_weather(ship["dest"], ship.get("eta_reported"), now)
    nodes, eta, phase_now = build_future(fix_time, ship, speed, ship["dest"])
    fc = fetch_forecast(now)
    times = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in fc["times"]]
    depart = PLAN[0][0]
    end = PLAN[-1][0]

    along = []
    for ti, t in enumerate(times):
        if t < depart - timedelta(hours=3) or t > end + timedelta(hours=3):
            continue
        past = t <= fix_time
        if past:
            p = pos_on_track(cur, t)
            if not p:
                continue
            lat, lon = p
            ph, place = phase_at(t), ""
            if nm((lat, lon), USHUAIA) > 90 and lat > -62 and ph in ("beagle", "port"):
                ph = "drake_s"
            nxt = pos_on_track(cur, t + timedelta(hours=1)) or (ship["lat"], ship["lon"])
        else:
            lat, lon, ph, place = pos_on(nodes, t)
            n2 = pos_on(nodes, t + timedelta(hours=1))
            nxt = (n2[0], n2[1])
        moving = nm((lat, lon), nxt) > 2
        row = {
            "t": int(t.timestamp()), "lat": round(lat, 3), "lon": round(lon, 3),
            "phase": ph, "past": past, "place": place,
            "hdg": round(bearing((lat, lon), nxt)) if moving else None,
        }
        for v, key, nd in [("wave_height", "wave", 2), ("wave_period", "period", 1),
                           ("swell_wave_height", "swell", 2), ("swell_wave_period", "swell_period", 1),
                           ("wind_wave_height", "windwave", 2),
                           ("wind_speed_10m", "wind", 1), ("wind_gusts_10m", "gust", 1),
                           ("temperature_2m", "temp", 1), ("apparent_temperature", "feels", 1),
                           ("visibility", "vis", 0), ("precipitation", "precip", 1),
                           ("cloud_cover", "cloud", 0)]:
            x = sample(fc, v, ti, lat, lon)
            row[key] = None if x is None else round(x, nd)
        row["wave_dir"] = sample(fc, "wave_direction", ti, lat, lon, circular=True)
        row["wind_dir"] = sample(fc, "wind_direction_10m", ti, lat, lon, circular=True)
        row["code"] = sample(fc, "weather_code", ti, lat, lon, nearest=True)
        along.append(row)

    # map layers: keep only the steps the page can show
    keep = [i for i, t in enumerate(times) if fix_time - timedelta(hours=27) <= t <= end + timedelta(hours=3)]

    def layer(var, nd=1):
        def r(x):
            return None if x is None else (int(round(x)) if nd == 0 else round(x, nd))
        return [[r(fc["vars"][var][n][i]) for n in range(len(G_LATS) * len(G_LONS))] for i in keep]

    # observation log: one line per run where something changed
    log = load(STATE / "log.json", [])
    if not ship_error and (not log or log[-1]["t"] != int(fix_time.timestamp())):
        log.append({"t": int(fix_time.timestamp()), "lat": ship["lat"], "lon": ship["lon"],
                    "speed": ship.get("speed_kn"), "wave": ship.get("obs_wave_m"),
                    "wind_ms": ship.get("obs_wind_ms"), "gust_ms": ship.get("obs_gust_ms"),
                    "temp": ship.get("obs_temp_c")})
        log = log[-3000:]
        (STATE / "log.json").write_text(json.dumps(log), encoding="utf-8")

    sailed = sum(nm(a[:2], b[:2]) for a, b in zip(cur, cur[1:]))
    data = {
        "generated": now.isoformat(timespec="seconds"),
        "ship_tz": SHIP_TZ,
        "ship": {**ship, "phase": phase_now, "speed_used_kn": round(speed, 1),
                 "eta_landfall": int(eta.timestamp()) if eta else None,
                 "to_landfall_nm": round(nm((ship["lat"], ship["lon"]), PLAN[LANDFALL_IDX][1:3])) if eta else None,
                 "sailed_nm": round(sailed), "stale": bool(ship_error)},
        "forecast_fetched": fc["fetched"],
        "track": [[round(p[0], 3), round(p[1], 3), int(p[2].timestamp()) if p[2] else None] for p in thin(cur, 2)],
        "prev_track": [[round(p[0], 3), round(p[1], 3)] for p in thin(prev, 4)],
        "route": [[int(n[0].timestamp()), round(n[1], 3), round(n[2], 3), n[3], n[4]] for n in nodes],
        "plan": [[int(p[0].timestamp()), p[1], p[2], p[3], p[4]] for p in PLAN],
        "days": [{"d": d, "place": pl, "note": nt} for d, pl, nt in DAYS],
        "along": along,
        "grid": {"lons": G_LONS, "lats": G_LATS, "times": [int(times[i].timestamp()) for i in keep],
                 "wave": layer("wave_height"), "wind": layer("wind_speed_10m", 0),
                 "gust": layer("wind_gusts_10m", 0), "temp": layer("temperature_2m", 0),
                 "precip": layer("precipitation")},
        "log": [l for l in log][-400:],
    }
    payload = json.dumps(data, separators=(",", ":"))
    publish(payload)
    print(f"ok {now.isoformat()}  pos {ship['lat']:.3f},{ship['lon']:.3f}  {speed:.1f} kn  "
          f"phase {phase_now}  eta {eta.isoformat() if eta else '-'}  steps {len(along)}  "
          f"{len(payload) // 1024} KB" + ("  (ship data stale)" if ship_error else ""))


if __name__ == "__main__":
    main()
