"""Alps station truth: grade snowfall and daily highs against national stations.

Sources (both open data, CC BY 4.0; terms read 2026-12-01, see
docs/alps-station-truth.md):
- MeteoSwiss open data (data.geo.admin.ch, "Source: MeteoSwiss"):
  manual new snow hns000d0 (cm) from the ogd-nime network, daily max
  temperature tre200dx and 06 UTC automatic snow depth htoautd0 from ogd-smn.
- GeoSphere Austria dataset API, klima-v2-1d (240 requests/hour documented):
  tlmax, automatic snow depth sh at 06 UTC, shneu_manu (manual new snow).

Measurement contract (station day D, all UTC; docs/alps-station-truth.md):
- MeteoSwiss new snow: D 06:00 -> D+1 06:00 (timestamp = window start).
- MeteoSwiss daily max: D 00:00 -> D 23:50.
- GeoSphere tlmax: D-1 18:10 -> D 18:00.
- GeoSphere snow depth sh: observation term 06 UTC of D.
Forecasts are pulled in UTC (timezone=GMT) and aggregated into exactly these
windows, so the model and the station describe the same 24 hours.

Every fetch saves the raw bytes (gzip, named by the sha256 of the raw bytes)
before parsing; a receipt lists them, and replay_receipt() regrades offline.
Network access is MANUAL ONLY; nothing here is scheduled.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import random
from datetime import date, datetime, timedelta, timezone as utc_zone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from wxgrade.grade import LEADS, MODELS, PREVIOUS_RUNS_URL, grade, score_series

USER_AGENT = ("weather-model-grading/0.3 "
              "(+https://github.com/SamuelJWebber/weather-model-grading)")
MS_BASE = "https://data.geo.admin.ch/ch.meteoschweiz"
GS_DAILY = ("https://dataset.api.hub.geosphere.at/v1/station/historical/"
            "klima-v2-1d")
ARCHIVE_HOURLY = "https://archive-api.open-meteo.com/v1/archive"
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
RECEIPT_FORMAT = "wxgrade-alps-inputs-v1"
SNOW_THRESHOLD_CM = 5.0

# Window starts in hours after D 00:00 UTC. Instantaneous values (temperature)
# use hours in [start, start+24); hourly sums (snowfall, which Open-Meteo
# reports for the preceding hour) use hour labels in (start, start+24].
WINDOWS = {
    ("meteoswiss", "snowfall"): 6,       # D 06 -> D+1 06 UTC
    ("meteoswiss", "temperature_2m"): 0,  # D 00 -> D 23:50 UTC
    ("geosphere", "snowfall"): 6,        # sh at 06 UTC of D and D+1
    ("geosphere", "temperature_2m"): -5,  # D-1 18:10 -> D 18:00: hours 19..18
}

STATIONS = {
    "zermatt": {
        "source": "meteoswiss", "id": "ZER", "name": "Zermatt (MeteoSwiss ZER)",
        "lat": 46.029272, "lon": 7.752433, "elevation_m": 1638.0,
        "resort": "zermatt", "snow_truth": "hns000d0 manual new snow",
    },
    "andermatt": {
        "source": "meteoswiss", "id": "ANT", "name": "Andermatt (MeteoSwiss ANT)",
        "lat": 46.630914, "lon": 8.580553, "elevation_m": 1435.0,
        "resort": "andermatt", "snow_truth": "hns000d0 manual new snow",
    },
    "st_anton": {
        "source": "geosphere", "id": "119", "name": "St. Anton am Arlberg (GeoSphere 119)",
        "lat": 47.13139, "lon": 10.26667, "elevation_m": 1304.1,
        "resort": "st_anton",
        "snow_truth": "PROXY: 24 h increase of automatic 06 UTC snow depth (sh); "
                      "manual new snow (shneu_manu) is empty since 2026-11-19",
    },
}

# GeoSphere encodes "no snow" / "no precipitation" as -1 for these only.
GS_MINUS_ONE_IS_ZERO = {"rr", "sh", "sh_manu", "shneu_manu"}


# ---------------------------------------------------------------- parsers

def parse_meteoswiss_csv(text: str, param: str) -> dict[str, float]:
    """MeteoSwiss OGD daily CSV (';', 'dd.mm.yyyy HH:MM' UTC window start)."""
    out: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(text), delimiter=";"):
        raw = (row.get(param) or "").strip()
        if raw == "":
            continue
        d, m, y = row["reference_timestamp"][:10].split(".")
        out[f"{y}-{m}-{d}"] = float(raw)
    return out


def parse_geosphere_csv(text: str, param: str, station: str | None = None
                        ) -> dict[str, float]:
    """GeoSphere dataset-API CSV; -1 means zero only for snow/precip params."""
    out: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(text)):
        if station is not None and row.get("station") != station:
            continue
        raw = (row.get(param) or "").strip()
        if raw == "":
            continue
        value = float(raw)
        if param in GS_MINUS_ONE_IS_ZERO and value == -1.0:
            value = 0.0
        out[row["time"][:10]] = value
    return out


def depth_increase_proxy(depth: Mapping[str, float]) -> dict[str, float]:
    """New-snow proxy for day D: max(0, depth(D+1) - depth(D)), both at 06 UTC.

    A lower bound: settling and melt during the window hide part of the
    new snow, and wind can add or remove it.
    """
    out = {}
    for d, v in depth.items():
        nxt = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
        if nxt in depth:
            out[d] = max(0.0, depth[nxt] - v)
    return out


def window_aggregate(times: list[str], values: list, start_h: int,
                     reduce: str) -> dict[str, float]:
    """Aggregate an hourly UTC series into 24 h station windows.

    reduce="sum": hour label t covers (t-1h, t]; label in (start, start+24].
    reduce="max": instantaneous at t; t in [start, start+24).
    Only complete windows (24 non-missing hours) are returned.
    """
    acc: dict[str, list[float]] = {}
    shift = timedelta(hours=start_h) + (timedelta(hours=1) if reduce == "sum"
                                        else timedelta(0))
    for t, v in zip(times, values):
        if v is None:
            continue
        ts = datetime.fromisoformat(t)
        day = (ts - shift).date().isoformat()
        acc.setdefault(day, []).append(float(v))
    out = {}
    for day, vals in acc.items():
        if len(vals) != 24:
            continue
        out[day] = round(sum(vals), 3) if reduce == "sum" else max(vals)
    return out


# ---------------------------------------------------------------- fetching

class RawStore:
    """Save raw response bytes before parsing; replay reads them back."""

    def __init__(self, root: str | Path, allow_fetch: bool = True,
                 opener: Callable[[str], bytes] | None = None):
        self.root = Path(root)
        self.allow_fetch = allow_fetch
        self.opener = opener or _http_get
        self.records: list[dict[str, Any]] = []

    def get(self, role: str, url: str) -> bytes:
        if not self.allow_fetch:
            raise RuntimeError(f"network forbidden in replay: {url}")
        body = self.opener(url)
        digest = hashlib.sha256(body).hexdigest()
        path = self.root / f"{digest}.gz"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(body, mtime=0))
        self.records.append({"role": role, "url": url, "sha256": digest,
                             "path": path.as_posix(), "bytes": len(body),
                             "fetched_utc": datetime.now(utc_zone.utc).isoformat()})
        return body


PAUSE_S = 2.0  # between requests; GeoSphere documents 240/hour, MeteoSwiss no number


def _http_get(url: str) -> bytes:
    """One request, project User-Agent; any HTTP error propagates (no retry)."""
    import time
    time.sleep(PAUSE_S)
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=60) as resp:
        return resp.read()


def load_raw(record: Mapping[str, Any], base: str | Path = ".") -> bytes:
    data = (Path(base) / record["path"]).read_bytes()
    if record.get("kind") == "repo_daily_receipt":  # sha256 names the .gz itself
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError(f"daily receipt differs from its sha256: {record['path']}")
        return gzip.decompress(data)
    body = gzip.decompress(data)
    if hashlib.sha256(body).hexdigest() != record["sha256"]:
        raise ValueError(f"raw file differs from its sha256: {record['path']}")
    return body


def station_urls(key: str, start: str, end: str) -> dict[str, str]:
    st = STATIONS[key]
    if st["source"] == "meteoswiss":
        s = st["id"].lower()
        return {"station_snow": f"{MS_BASE}.ogd-nime/{s}/ogd-nime_{s}_d_recent.csv",
                "station_temp": f"{MS_BASE}.ogd-smn/{s}/ogd-smn_{s}_d_recent.csv"}
    qs = urlencode({"parameters": "tlmax,tlmax_flag,rr,sh,sh_flag,shneu_manu",
                    "station_ids": st["id"], "start": start, "end": end,
                    "output_format": "csv"})
    return {"station_all": f"{GS_DAILY}?{qs}"}


def forecast_url(lat: float, lon: float, model: str, past_days: int) -> str:
    hourly = ",".join(f"{v}_previous_day{n}" for v in ("snowfall", "temperature_2m")
                      for n in LEADS)
    return f"{PREVIOUS_RUNS_URL}?" + urlencode({
        "latitude": lat, "longitude": lon, "hourly": hourly, "models": model,
        "past_days": past_days, "forecast_days": 1, "timezone": "GMT"})


def archive_url(lat: float, lon: float, start: str, end: str) -> str:
    return f"{ARCHIVE_HOURLY}?" + urlencode({
        "latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
        "hourly": "snowfall,temperature_2m", "timezone": "GMT"})


def station_actuals(key: str, bodies: Mapping[str, bytes]) -> dict[str, dict[str, float]]:
    st = STATIONS[key]
    if st["source"] == "meteoswiss":
        snow = bodies["station_snow"].decode("latin-1")
        temp = bodies["station_temp"].decode("latin-1")
        return {"snowfall": parse_meteoswiss_csv(snow, "hns000d0"),
                "temperature_2m": parse_meteoswiss_csv(temp, "tre200dx"),
                "depth_06utc": parse_meteoswiss_csv(temp, "htoautd0")}
    text = bodies["station_all"].decode("utf-8")
    depth = parse_geosphere_csv(text, "sh")
    return {"snowfall": depth_increase_proxy(depth),
            "temperature_2m": parse_geosphere_csv(text, "tlmax"),
            "depth_06utc": depth,
            "manual_new_snow": parse_geosphere_csv(text, "shneu_manu")}


# ---------------------------------------------------------------- scoring

def bootstrap_ci(errors: list[float], base_errors: list[float] | None = None,
                 n_boot: int = 2000, seed: int = 0) -> dict[str, Any]:
    """90% day-resampling interval for MAE (and MAE minus persistence MAE)."""
    n = len(errors)
    if n < 3:
        return {"mae_90": None, "skill_gap_90": None}
    rng = random.Random(seed)
    maes, gaps = [], []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        mae = sum(abs(errors[i]) for i in idx) / n
        maes.append(mae)
        if base_errors is not None:
            gaps.append(mae - sum(abs(base_errors[i]) for i in idx) / n)
    def q(xs):
        xs = sorted(xs)
        return [round(xs[int(0.05 * len(xs))], 3), round(xs[int(0.95 * len(xs)) - 1], 3)]
    return {"mae_90": q(maes), "skill_gap_90": q(gaps) if gaps else None}


def detection(pred: Mapping[str, float], actual: Mapping[str, float], dates,
              threshold: float = SNOW_THRESHOLD_CM) -> dict[str, int]:
    hits = misses = false_alarms = 0
    for d in dates:
        p, a = pred[d] >= threshold, actual[d] >= threshold
        hits += p and a
        misses += a and not p
        false_alarms += p and not a
    return {"threshold_cm": threshold, "hits": hits, "misses": misses,
            "false_alarms": false_alarms}


def enrich_rows(rows: list[dict], forecasts, actual, variable: str) -> list[dict]:
    """Add bootstrap intervals and, for snowfall, totals and detection."""
    out = []
    for r in rows:
        dates = r["paired_dates"]
        pred = forecasts[r["model"], r["lead_days"]]
        errs = [pred[d] - actual[d] for d in dates]
        base = []
        for d in dates:
            prev = (date.fromisoformat(d) - timedelta(days=r["lead_days"])).isoformat()
            base.append(actual[prev] - actual[d])
        extra = bootstrap_ci(errs, base)
        if variable == "snowfall":
            extra.update(total_pred_cm=round(sum(pred[d] for d in dates), 1),
                         total_obs_cm=round(sum(actual[d] for d in dates), 1),
                         obs_snow_days=sum(actual[d] > 0 for d in dates),
                         detection=detection(pred, actual, dates))
        out.append({**r, **extra})
    return out


def _to_utc_labels(times: list[str], tz: str) -> list[str]:
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(tz)
    return [datetime.fromisoformat(t).replace(tzinfo=zone).astimezone(utc_zone.utc)
            .strftime("%Y-%m-%dT%H:%M") for t in times]


def hourly_forecasts(bodies: Mapping[str, bytes], variable: str,
                     conflicts: list | None = None
                     ) -> dict[tuple[str, int], dict[str, float]]:
    """Hourly UTC forecast values per (model, lead), °C for temperature.

    Accepts direct previous-runs pulls (role forecast_<model>, timezone GMT)
    and the repo's daily-run receipts (role daily_<variable>:<sha8>), which
    hold local-time hourly values, temperature in °F. Where receipts overlap,
    the one fetched LATER wins (the newest hours of a pull can still be
    revised); hours at or after a receipt's fetch time are dropped; every
    remaining disagreement over 0.06 is appended to `conflicts`.
    """
    chunks = []  # (received_utc, key, utc_times, values, fahrenheit)
    for role, body in bodies.items():
        if role.startswith("forecast_"):
            h = json.loads(body)["hourly"]
            for lead in LEADS:
                chunks.append(("", (role[len("forecast_"):], lead), h["time"],
                               h[f"{variable}_previous_day{lead}"], False))
        elif role.startswith(f"daily_{variable}:"):
            receipt = json.loads(body)
            tz = receipt["location"]["timezone"]
            for rec in receipt["forecasts"]:
                h = rec["response"]["hourly"]
                units = rec["response"].get("hourly_units", {})
                name = f"{variable}_previous_day{rec['lead_days']}"
                fahrenheit = variable == "temperature_2m" and "F" in units.get(name, "°F")
                received = rec.get("received_utc", "")
                # hours at or after the fetch are not real lead-N values (the API
                # fills them provisionally; seen 2026-12-01: flat values later
                # revised by up to 9 °C), so a receipt only counts for its past
                cutoff = received[:16].replace(" ", "T") if received else "9999"
                pairs = [(t, v) for t, v in zip(_to_utc_labels(h["time"], tz), h[name])
                         if t < cutoff]
                chunks.append((received, (rec["model"], rec["lead_days"]),
                               [t for t, _ in pairs], [v for _, v in pairs], fahrenheit))
    out: dict[tuple[str, int], dict[str, float]] = {}
    for received, key, times, values, fahrenheit in sorted(chunks, key=lambda c: (c[0], c[1])):
        series = out.setdefault(key, {})
        for t, v in zip(times, values):
            if v is None:
                continue
            v = float(v)
            if fahrenheit:
                v = round((v - 32.0) * 5.0 / 9.0, 2)
            if t in series and abs(series[t] - v) > 0.06 and conflicts is not None:
                conflicts.append({"model": key[0], "lead_days": key[1], "time_utc": t,
                                  "earlier": series[t], "later": v, "later_fetch": received})
            series[t] = v
    return out


def score_station(key: str, bodies: Mapping[str, bytes], start: str, end: str
                  ) -> dict[str, Any]:
    """Grade every model/lead (and the archive, when pulled) against one station."""
    st = STATIONS[key]
    actuals = station_actuals(key, bodies)
    result: dict[str, Any] = {"station": key, "variables": {}}
    for variable, reduce in (("snowfall", "sum"), ("temperature_2m", "max")):
        start_h = WINDOWS[st["source"], variable]
        in_window = lambda d: start <= d <= end
        lagged_start = (date.fromisoformat(start) - timedelta(days=max(LEADS))).isoformat()
        actual = {d: v for d, v in actuals[variable].items() if lagged_start <= d <= end}
        forecasts = {}
        conflicts: list = []
        for (model, lead), series in hourly_forecasts(bodies, variable, conflicts).items():
            times = sorted(series)
            agg = window_aggregate(times, [series[t] for t in times], start_h, reduce)
            forecasts[model, lead] = {d: v for d, v in agg.items() if in_window(d)}
        rows = enrich_rows(grade(forecasts, actual), forecasts, actual, variable)
        target = {d: v for d, v in actual.items() if in_window(d)}
        block = {"window_start_hour_utc": start_h, "reduce": reduce,
                 "station_days": len(target), "rows": rows, "archive_vs_station": None,
                 "receipt_overlap_conflicts": {"count": len(conflicts),
                                               "max_abs": round(max((abs(c["later"] - c["earlier"])
                                                                     for c in conflicts), default=0.0), 2),
                                               "examples": conflicts[:5]}}
        if "archive" in bodies:
            arch = json.loads(bodies["archive"])["hourly"]
            arch_series = {d: v for d, v in window_aggregate(
                arch["time"], arch[variable], start_h, reduce).items() if in_window(d)}
            block["archive_vs_station"] = score_series(arch_series, target)
            if variable == "snowfall":
                block["archive_vs_station"]["total_archive_cm"] = round(
                    sum(arch_series[d] for d in target if d in arch_series), 1)
                block["archive_vs_station"]["total_obs_cm"] = round(sum(target.values()), 1)
        result["variables"][variable] = block
    return result


def proxy_check(actuals: Mapping[str, Mapping[str, float]], start: str, end: str
                ) -> dict[str, Any] | None:
    """Where a station has both manual new snow and 06 UTC depth, measure how
    much the depth-increase proxy undercounts (calibrates the St. Anton proxy)."""
    if "depth_06utc" not in actuals or not actuals.get("snowfall"):
        return None
    proxy = depth_increase_proxy(actuals["depth_06utc"])
    days = [d for d in sorted(proxy) if start <= d <= end and d in actuals["snowfall"]]
    if not days:
        return None
    return {"days": len(days),
            "manual_total_cm": round(sum(actuals["snowfall"][d] for d in days), 1),
            "proxy_total_cm": round(sum(proxy[d] for d in days), 1)}


# ---------------------------------------------------------------- run / replay

def collect(start: str, end: str, raw_root: str | Path,
            opener: Callable[[str], bytes] | None = None) -> dict[str, Any]:
    """MANUAL ONLY. One request at a time; any HTTP error stops the run."""
    store = RawStore(raw_root, opener=opener)
    today = datetime.now(utc_zone.utc).date()
    past_days = (today - date.fromisoformat(start)).days + 2
    fetch_start = (date.fromisoformat(start) - timedelta(days=max(LEADS) + 2)).isoformat()
    fetch_end = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    lats = [STATIONS[k]["lat"] for k in STATIONS]
    lons = [STATIONS[k]["lon"] for k in STATIONS]
    store.get("elevation", f"{ELEVATION_URL}?" + urlencode(
        {"latitude": ",".join(map(str, lats)), "longitude": ",".join(map(str, lons))}))
    for key, st in STATIONS.items():
        for role, url in station_urls(key, fetch_start, fetch_end).items():
            store.get(f"{key}:{role}", url)
        for model in MODELS:
            store.get(f"{key}:forecast_{model}", forecast_url(st["lat"], st["lon"], model, past_days))
        store.get(f"{key}:archive", archive_url(st["lat"], st["lon"], fetch_start, fetch_end))
    return {"format": RECEIPT_FORMAT, "window": [start, end],
            "attribution": "Source: MeteoSwiss (CC BY 4.0); GeoSphere Austria (CC BY 4.0); "
                           "Open-Meteo (CC BY 4.0)",
            "inputs": store.records}


def _km(a, b) -> float:
    import math
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(h))


RESORT_LABELS = {"zermatt": "Zermatt, CH", "andermatt": "Andermatt, CH",
                 "st_anton": "St. Anton am Arlberg, AT"}


def receipt_from_saved(start: str, end: str, raw_root: str | Path,
                       station_files: list[dict[str, str]],
                       daily_dir: str | Path = "results/daily/raw/daily-inputs"
                       ) -> dict[str, Any]:
    """Build a receipt without any network: station files already downloaded
    (role, url, local path, fetched note) plus the daily run's saved Open-Meteo
    receipts for the three resorts. Station bytes are copied into raw_root."""
    raw_root = Path(raw_root)
    inputs = []
    for f in station_files:
        body = Path(f["local_path"]).read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        path = raw_root / f"{digest}.gz"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(body, mtime=0))
        inputs.append({"role": f["role"], "url": f["url"], "sha256": digest,
                       "path": path.as_posix(), "bytes": len(body),
                       "fetched_utc": f["fetched_utc"]})
    for gz in sorted(Path(daily_dir).glob("*.json.gz")):
        data = gz.read_bytes()
        rec = json.loads(gzip.decompress(data))
        for key, label in RESORT_LABELS.items():
            if rec["location"]["label"] == label:
                inputs.append({"role": f"{key}:daily_{rec['variable']}:{gz.name[:8]}",
                               "kind": "repo_daily_receipt", "path": gz.as_posix(),
                               "sha256": hashlib.sha256(data).hexdigest(),
                               "url": "see the receipt's own forecast URLs"})
    return {"format": RECEIPT_FORMAT, "window": [start, end],
            "forecast_source": "the daily run's saved Open-Meteo previous-runs receipts "
                               "(resort points); no new forecast request",
            "attribution": "Source: MeteoSwiss (CC BY 4.0); GeoSphere Austria (CC BY 4.0); "
                           "Open-Meteo (CC BY 4.0)",
            "inputs": inputs}


def grade_receipt(receipt: Mapping[str, Any], base: str | Path = ".") -> dict[str, Any]:
    """Offline: parse saved raw inputs and grade all stations."""
    start, end = receipt["window"]
    by_station: dict[str, dict[str, bytes]] = {}
    elevation = None
    for rec in receipt["inputs"]:
        body = load_raw(rec, base)
        if rec["role"] == "elevation":
            elevation = json.loads(body)["elevation"]
            continue
        key, role = rec["role"].split(":", 1)
        by_station.setdefault(key, {})[role] = body
    out = {"window": [start, end], "stations": {}}
    for i, (key, bodies) in enumerate(by_station.items()):
        st = STATIONS[key]
        res = score_station(key, bodies, start, end)
        fc = next(v for k, v in sorted(bodies.items())
                  if k.startswith(("forecast_", "daily_")))
        fc = json.loads(fc)
        grid = fc.get("elevation") or fc["forecasts"][0]["response"].get("elevation")
        point = (fc["location"]["lat"], fc["location"]["lon"]) if "location" in fc \
            else (st["lat"], st["lon"])
        res["forecast_point"] = {"lat": point[0], "lon": point[1],
                                 "km_from_station": round(_km(point, (st["lat"], st["lon"])), 2)}
        res["elevation"] = {
            "station_m": st["elevation_m"],
            "open_meteo_dem_m": elevation[list(STATIONS).index(key)] if elevation else None,
            "forecast_response_elevation_m": grid}
        res["proxy_check"] = proxy_check(station_actuals(key, bodies), start, end)
        out["stations"][key] = res
    return out


def write_artifacts(receipt: Mapping[str, Any], results: Mapping[str, Any],
                    out_dir: str | Path = "results") -> list[Path]:
    out_dir = Path(out_dir)
    blob = json.dumps(receipt, sort_keys=True, indent=1).encode()
    digest = hashlib.sha256(blob).hexdigest()
    rpath = out_dir / "raw" / "alps" / f"receipt_{digest}.json"
    rpath.parent.mkdir(parents=True, exist_ok=True)
    rpath.write_bytes(blob)
    end = results["window"][1]
    written = [rpath]
    for key, res in results["stations"].items():
        st = STATIONS[key]
        for variable, block in res["variables"].items():
            tag = variable.replace("_2m", "")
            path = out_dir / f"grading_alps-{key}_{tag}_{end}.json"
            path.write_text(json.dumps({
                "station": {k: st[k] for k in ("source", "id", "name", "lat", "lon",
                                               "elevation_m", "snow_truth")},
                "variable": variable, "units": "cm" if variable == "snowfall" else "degC",
                "window": results["window"], "elevation": res["elevation"],
                "proxy_check": res["proxy_check"], **block,
                "label": "retrospective; replayed offline from saved inputs",
                "input_receipt": {"path": rpath.as_posix(), "sha256": digest},
            }, indent=2, sort_keys=True) + "\n")
            written.append(path)
    return written


def replay(receipt_path: str | Path, base: str | Path = ".") -> dict[str, Any]:
    """Regrade from a saved receipt with the network forbidden, and check that
    the saved grading files match."""
    receipt_path = Path(receipt_path)
    blob = receipt_path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != receipt_path.stem.split("_", 1)[1]:
        raise ValueError("receipt sha256 differs from its file name")
    results = grade_receipt(json.loads(blob), base)
    end = results["window"][1]
    for key, res in results["stations"].items():
        for variable, block in res["variables"].items():
            tag = variable.replace("_2m", "")
            saved = receipt_path.parent.parent.parent / f"grading_alps-{key}_{tag}_{end}.json"
            if saved.exists():
                rows = json.loads(saved.read_text())["rows"]
                if rows != json.loads(json.dumps(block["rows"])):
                    raise ValueError(f"replayed rows differ from {saved}")
    return results


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--live", nargs=2, metavar=("START", "END"),
                   help="MANUAL ONLY: pull and grade START..END (station days).")
    g.add_argument("--replay", metavar="RECEIPT")
    p.add_argument("--output-dir", default="results")
    a = p.parse_args(argv)
    if a.live:
        receipt = collect(a.live[0], a.live[1], Path(a.output_dir) / "raw" / "alps")
        results = grade_receipt(receipt)
        for path in write_artifacts(receipt, results, a.output_dir):
            print(path)
    else:
        results = replay(a.replay)
    print(json.dumps(summary_table(results), indent=1))
    return 0


def summary_table(results: Mapping[str, Any]) -> list[dict]:
    rows = []
    for key, res in results["stations"].items():
        for variable, block in res["variables"].items():
            for r in block["rows"]:
                rows.append({"station": key, "variable": variable, "model": r["model"],
                             "lead": r["lead_days"], "n": r["n"], "mae": r["mae"],
                             "bias": r["bias"], "persistence_mae": r["persistence_mae"],
                             "mae_90": r["mae_90"]})
    return rows


if __name__ == "__main__":
    raise SystemExit(main())


def readme_tables(results_dir: str | Path = "results", end: str = "2026-11-30") -> str:
    """Markdown tables built from the saved grading files (README must match)."""
    lines = []
    for variable, unit in (("snowfall", "cm"), ("temperature", "°C")):
        lines.append(f"**{'Snowfall' if variable == 'snowfall' else 'Daily high'} ({unit}), "
                     "station window, n paired days, MAE [90% bootstrap], bias, persistence MAE"
                     + (", forecast/observed total" if variable == "snowfall" else "") + "**")
        lines.append("")
        head = "| Site | Model | Lead | n | MAE [90%] | Bias | Persist. MAE |"
        sep = "|---|---|---|---|---|---|---|"
        if variable == "snowfall":
            head += " Total f/o |"
            sep += "---|"
        lines += [head, sep]
        for key in STATIONS:
            g = json.loads((Path(results_dir) / f"grading_alps-{key}_{variable}_{end}.json").read_text())
            for r in g["rows"]:
                if r["n"] == 0:
                    continue
                lo, hi = r["mae_90"]
                row = (f"| {key} | {r['model']} | {r['lead_days']} | {r['n']} | "
                       f"{r['mae']:.2f} [{lo:.2f}, {hi:.2f}] | {r['bias']:+.2f} | "
                       f"{r['persistence_mae']:.2f} |")
                if variable == "snowfall":
                    row += f" {r['total_pred_cm']:.1f}/{r['total_obs_cm']:.1f} |"
                lines.append(row)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
