"""Offline tests for wxgrade.alps (MeteoSwiss / GeoSphere station truth)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError

import pytest

from wxgrade import alps

FIX = Path(__file__).parent / "fixtures"


def test_parse_meteoswiss_new_snow_and_dates():
    text = (FIX / "meteoswiss_nime_ant_d.csv").read_text()
    snow = alps.parse_meteoswiss_csv(text, "hns000d0")
    assert snow["2026-11-20"] == 19.0 and snow["2026-11-23"] == 17.0
    # manual depth on the next morning carries the new snow labelled the day
    # before: the timestamp is the START of the 06->06 UTC window
    depth = alps.parse_meteoswiss_csv(text, "hto000d0")
    assert depth["2026-11-21"] == snow["2026-11-20"]


def test_parse_meteoswiss_skips_missing():
    text = "station_abbr;reference_timestamp;hns000d0\nZER;01.12.2026 00:00;\nZER;02.12.2026 00:00;3\n"
    assert alps.parse_meteoswiss_csv(text, "hns000d0") == {"2026-12-02": 3.0}


def test_parse_geosphere_minus_one_only_for_snow():
    text = (FIX / "geosphere_klima_1d_119.csv").read_text()
    depth = alps.parse_geosphere_csv(text, "sh")
    assert depth["2026-11-27"] == 9.0
    manual = alps.parse_geosphere_csv(text, "shneu_manu")
    assert manual == {}  # empty since 2026-11-19: missing, not zero
    t = "time,station,tlmax,sh\n2026-11-01T00:00+00:00,119,-1.0,-1.0\n"
    assert alps.parse_geosphere_csv(t, "tlmax") == {"2026-11-01": -1.0}
    assert alps.parse_geosphere_csv(t, "sh") == {"2026-11-01": 0.0}


def test_depth_increase_proxy():
    depth = {"2026-11-26": 0.0, "2026-11-27": 9.0, "2026-11-28": 6.0}
    assert alps.depth_increase_proxy(depth) == {"2026-11-26": 9.0, "2026-11-27": 0.0}


def _hours(start: str, n: int):
    t0 = datetime.fromisoformat(start)
    return [(t0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]


def test_window_sum_06_utc_boundary():
    times = _hours("2026-11-20T00:00", 72)
    values = [0.0] * 72
    values[6] = 5.0   # label 06:00 = 05-06 UTC -> belongs to Nov 19's window
    values[7] = 2.0   # label 07:00 = 06-07 UTC -> first hour of Nov 20
    values[30] = 1.0  # label Nov 21 06:00 -> last hour of Nov 20
    out = alps.window_aggregate(times, values, 6, "sum")
    assert out["2026-11-20"] == 3.0
    assert "2026-11-19" not in out  # incomplete window dropped
    assert out["2026-11-21"] == 0.0


def test_window_max_geosphere_18_utc():
    times = _hours("2026-11-19T00:00", 72)
    values = [0.0] * 72
    values[24 + 18] = 9.0  # Nov 20 18:00 -> still Nov 20 (window ends 18:00)
    values[24 + 19] = 7.0  # Nov 20 19:00 -> Nov 21
    out = alps.window_aggregate(times, values, -5, "max")
    assert out["2026-11-20"] == 9.0 and out["2026-11-21"] == 7.0


def test_window_drops_missing_hours():
    times = _hours("2026-11-20T00:00", 48)
    values = [1.0] * 48
    values[10] = None
    out = alps.window_aggregate(times, values, 0, "max")
    assert "2026-11-20" not in out and out["2026-11-21"] == 1.0


def test_detection_counts():
    pred = {"a": 6.0, "b": 0.0, "c": 8.0}
    act = {"a": 10.0, "b": 7.0, "c": 1.0}
    assert alps.detection(pred, act, ["a", "b", "c"]) == {
        "threshold_cm": 5.0, "hits": 1, "misses": 1, "false_alarms": 1}


def _fake_bodies(start: date, days: int):
    """Synthetic responses for every URL collect() requests."""
    hours = _hours(f"{start - timedelta(days=8)}T00:00", (days + 12) * 24)
    snow = [0.5 if h.endswith(("08:00", "09:00")) else 0.0 for h in hours]
    temp = [float(int(h[11:13]) % 7) for h in hours]
    hourly = {"time": hours}
    for lead in alps.LEADS:
        hourly[f"snowfall_previous_day{lead}"] = snow
        hourly[f"temperature_2m_previous_day{lead}"] = temp
    forecast = json.dumps({"elevation": 1600.0, "hourly": hourly}).encode()
    archive = json.dumps({"hourly": {"time": hours, "snowfall": snow,
                                     "temperature_2m": temp}}).encode()
    dates = [start - timedelta(days=8) + timedelta(days=i) for i in range(days + 10)]
    nime = "station_abbr;reference_timestamp;rre150d0;hns000d0;hto000d0\n" + "".join(
        f"X;{d:%d.%m.%Y} 00:00;0;{i % 3};0\n" for i, d in enumerate(dates))
    smn = "station_abbr;reference_timestamp;tre200dx;htoautd0\n" + "".join(
        f"X;{d:%d.%m.%Y} 00:00;{i % 5};{i}\n" for i, d in enumerate(dates))
    gs = "time,station,tlmax,tlmax_flag,rr,sh,sh_flag,shneu_manu\n" + "".join(
        f"{d}T00:00+00:00,119,{i % 4},10,0,{i},10,\n" for i, d in enumerate(dates))

    def opener(url: str) -> bytes:
        if "elevation" in url:
            return json.dumps({"elevation": [1600.0, 1440.0, 1300.0]}).encode()
        if "ogd-nime" in url:
            return nime.encode("latin-1")
        if "ogd-smn" in url:
            return smn.encode("latin-1")
        if "geosphere" in url:
            return gs.encode()
        if "archive" in url:
            return archive
        return forecast
    return opener


def test_collect_grade_write_and_replay_offline(tmp_path, monkeypatch):
    start = date(2026, 11, 1)
    opener = _fake_bodies(start, 30)
    receipt = alps.collect("2026-11-01", "2026-11-30", tmp_path / "raw" / "alps", opener=opener)
    assert len(receipt["inputs"]) == 1 + 7 + 7 + 6  # GeoSphere is one file, MeteoSwiss two
    results = alps.grade_receipt(receipt)
    written = alps.write_artifacts(receipt, results, tmp_path)
    assert len(written) == 1 + 3 * 2
    snow = json.loads((tmp_path / "grading_alps-zermatt_snowfall_2026-11-30.json").read_text())
    row = snow["rows"][0]
    assert row["n"] == 30 and row["mae_90"] is not None and "detection" in row
    assert snow["elevation"]["open_meteo_dem_m"] == 1600.0
    temp = json.loads((tmp_path / "grading_alps-st_anton_temperature_2026-11-30.json").read_text())
    assert temp["window_start_hour_utc"] == -5 and temp["rows"][0]["n"] == 30
    # replay with the network forbidden
    def no_net(*a, **k):
        raise AssertionError("network used during replay")
    monkeypatch.setattr(alps, "urlopen", no_net)
    replayed = alps.replay(written[0])
    assert replayed["stations"]["zermatt"]["variables"]["snowfall"]["rows"][0]["mae"] == row["mae"]


def test_replay_detects_changed_rows(tmp_path):
    opener = _fake_bodies(date(2026, 11, 1), 30)
    receipt = alps.collect("2026-11-01", "2026-11-30", tmp_path / "raw" / "alps", opener=opener)
    written = alps.write_artifacts(receipt, alps.grade_receipt(receipt), tmp_path)
    path = tmp_path / "grading_alps-andermatt_snowfall_2026-11-30.json"
    data = json.loads(path.read_text())
    data["rows"][0]["mae"] = 99.0
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        alps.replay(written[0])


def test_http_403_stops_collection(tmp_path):
    calls = []
    def opener(url):
        calls.append(url)
        raise HTTPError(url, 403, "Forbidden", None, None)
    with pytest.raises(HTTPError):
        alps.collect("2026-11-01", "2026-11-30", tmp_path, opener=opener)
    assert len(calls) == 1


def test_replay_store_forbids_fetch(tmp_path):
    store = alps.RawStore(tmp_path, allow_fetch=False)
    with pytest.raises(RuntimeError):
        store.get("x", "https://example.invalid")


def _daily_receipt(received: str, temps_f: list, start_local: str = "2026-11-24T00:00"):
    hourly = {"time": _hours(start_local, len(temps_f)),
              "temperature_2m_previous_day1": temps_f}
    return json.dumps({"location": {"timezone": "Europe/Zurich", "lat": 46.63, "lon": 8.59},
                       "forecasts": [{"model": "m", "lead_days": 1, "received_utc": received,
                                      "response": {"hourly": hourly, "hourly_units": {
                                          "temperature_2m_previous_day1": "°F"}}}]}).encode()


def test_daily_receipt_to_utc_celsius_and_fetch_cutoff():
    # local 00:00 CET = 23:00 UTC the day before; fetched at 02:30 UTC on the 24th
    body = _daily_receipt("2026-11-24T02:30:00+00:00", [32.0, 41.0, 50.0, 59.0, 68.0])
    out = alps.hourly_forecasts({"daily_temperature_2m:aaaa": body}, "temperature_2m")
    assert out[("m", 1)] == {"2026-11-23T23:00": 0.0, "2026-11-24T00:00": 5.0,
                             "2026-11-24T01:00": 10.0, "2026-11-24T02:00": 15.0}


def test_daily_receipts_later_fetch_wins_and_conflicts_recorded():
    early = _daily_receipt("2026-11-24T12:00:00+00:00", [32.0, 32.0])
    late = _daily_receipt("2026-11-25T12:00:00+00:00", [32.0, 50.0])
    conflicts = []
    out = alps.hourly_forecasts({"daily_temperature_2m:b": late, "daily_temperature_2m:a": early},
                                "temperature_2m", conflicts)
    assert out[("m", 1)]["2026-11-24T00:00"] == 10.0
    assert len(conflicts) == 1 and conflicts[0]["earlier"] == 0.0


def test_committed_alps_artifacts_replay_offline(monkeypatch):
    """Every results/grading_alps-* file regrades from saved inputs, no network."""
    def no_net(*a, **k):
        raise AssertionError("network used during replay")
    monkeypatch.setattr(alps, "urlopen", no_net)
    root = Path(__file__).resolve().parent.parent
    monkeypatch.chdir(root)
    receipts = sorted(Path("results/raw/alps").glob("receipt_*.json"))
    assert receipts, "no Alps receipt committed"
    graded = set()
    for receipt in receipts:
        results = alps.replay(receipt)  # raises if any saved row differs
        graded |= {f"grading_alps-{k}_{v.replace('_2m', '')}_{results['window'][1]}.json"
                   for k, s in results["stations"].items() for v in s["variables"]}
    assert {p.name for p in Path("results").glob("grading_alps-*.json")} <= graded


def test_readme_tables_equal_artifacts():
    root = Path(__file__).resolve().parent.parent
    readme = (root / "README.md").read_text()
    assert alps.readme_tables(root / "results") in readme
