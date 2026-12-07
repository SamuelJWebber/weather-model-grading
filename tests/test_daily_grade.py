import gzip
import importlib.util
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from wxgrade import grade as grading

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "daily_grade.py"
spec = importlib.util.spec_from_file_location("daily_grade", SCRIPT)
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)

daily.PAUSE_SECONDS = 0
daily.RETRY_BACKOFF_SECONDS = 0

DAYS = [f"2026-11-{d:02d}" for d in range(10, 22)]


def mock_provider(url):
    params = parse_qs(urlsplit(url).query)
    if "daily" in params:
        var = params["daily"][0]
        values = [0.0 if var == "snowfall_sum" else 40.0 + i for i in range(len(DAYS))]
        return {"daily": {"time": DAYS, var: values}}
    var = params["hourly"][0]
    times, values = [], []
    for i, day in enumerate(DAYS):
        for hour in range(24):
            times.append(f"{day}T{hour:02d}:00")
            values.append(0.0 if var.startswith("snowfall") else 41.0 + i)
    return {"hourly": {"time": times, var: values}}


def test_ok_run_writes_receipts_log_latest_and_subject(tmp_path, monkeypatch):
    monkeypatch.setattr(grading, "fetch_json", mock_provider)
    subject = tmp_path / "subject.txt"
    out = tmp_path / "daily"
    assert daily.main(["--output-dir", str(out), "--subject-file", str(subject)]) == 0
    assert subject.read_text().startswith("grade: ")
    assert subject.read_text().splitlines()[0].endswith("(10 of 10 ok)")
    lines = (out / "runs.jsonl").read_text().splitlines()
    assert len(lines) == 1
    run = json.loads(lines[0])
    assert len(run["pairs"]) == 10 and all(p["ok"] for p in run["pairs"].values())
    assert run["start_utc"] and run["finish_utc"]
    latest = (out / "LATEST.md").read_text()
    assert "Open-Meteo archive, a reanalysis" in latest
    assert "St. Anton am Arlberg, AT: snowfall" in latest
    assert "no snow in the window; the scores carry no information" in latest
    assert "| model | lead | n | MAE | persistence MAE |" in latest

    receipt = out / run["pairs"]["nyc:temperature_2m"]["receipt"]

    def forbidden(*_):
        raise AssertionError("offline replay attempted a network request")
    monkeypatch.setattr(grading, "fetch_json", forbidden)
    rows = grading.replay_receipt(receipt)
    assert len(rows) == 12 and all(r["n"] >= 3 for r in rows)
    assert gzip.decompress(receipt.read_bytes())


def test_only_limits_the_pairs(tmp_path, monkeypatch):
    monkeypatch.setattr(grading, "fetch_json", mock_provider)
    out = tmp_path / "daily"
    assert daily.main(["--output-dir", str(out), "--only", "nyc:temperature_2m"]) == 0
    run = json.loads((out / "runs.jsonl").read_text())
    assert list(run["pairs"]) == ["nyc:temperature_2m"]


def test_http_429_stops_the_run_and_exits_1(tmp_path, monkeypatch):
    calls = []

    def limited(url):
        calls.append(url)
        raise HTTPError(url, 429, "Too Many Requests", {}, None)
    monkeypatch.setattr(grading, "fetch_json", limited)
    subject = tmp_path / "subject.txt"
    out = tmp_path / "daily"
    assert daily.main(["--output-dir", str(out), "--subject-file", str(subject)]) == 1
    assert len(calls) == 1, "the run must not retry or continue after a 429"
    run = json.loads((out / "runs.jsonl").read_text())
    assert run["pairs"]["nyc:temperature_2m"]["error"] == "HTTP 429"
    assert all(not p["ok"] for p in run["pairs"].values())
    assert subject.read_text().splitlines()[0].endswith("(0 of 10 ok)")
    assert (out / "LATEST.md").is_file()


def test_regrading_the_same_day_replaces_summaries_and_never_double_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(grading, "fetch_json", mock_provider)
    out = tmp_path / "daily"
    assert daily.main(["--output-dir", str(out)]) == 0
    first = sorted(p.name for p in out.glob("grading_*.json"))
    receipts = sorted(p.name for p in (out / "raw" / "daily-inputs").glob("*.json.gz"))
    assert daily.main(["--output-dir", str(out)]) == 0
    assert sorted(p.name for p in out.glob("grading_*.json")) == first
    assert len(first) == 10
    # each pull keeps its own receipt (they embed received_utc); the summary, which is
    # what LATEST.md reports, is replaced and points at an existing receipt
    after = sorted(p.name for p in (out / "raw" / "daily-inputs").glob("*.json.gz"))
    assert set(receipts) <= set(after)
    for summary_file in out.glob("grading_*.json"):
        ref = json.loads(summary_file.read_text())["input_receipt"]["path"]
        assert (out / ref).is_file()
    # runs.jsonl is a log (one line per run); LATEST.md has one table per pair, not two
    assert len((out / "runs.jsonl").read_text().splitlines()) == 2
    latest = (out / "LATEST.md").read_text()
    assert latest.count("## New York City: temperature_2m") == 1


def test_one_retry_for_a_handshake_timeout_but_never_for_429(tmp_path, monkeypatch):
    import ssl
    from urllib.error import URLError
    state = {"n": 0}

    def flaky(url):
        state["n"] += 1
        if state["n"] == 1:
            raise URLError(ssl.SSLError("_ssl.c:994: The handshake operation timed out"))
        return mock_provider(url)
    monkeypatch.setattr(grading, "fetch_json", flaky)
    out = tmp_path / "daily"
    assert daily.main(["--output-dir", str(out), "--only", "nyc:temperature_2m"]) == 0
    assert json.loads((out / "runs.jsonl").read_text())["timeout_retries"] == 1

    calls = []

    def limited(url):
        calls.append(url)
        raise HTTPError(url, 429, "Too Many Requests", {}, None)
    monkeypatch.setattr(grading, "fetch_json", limited)
    assert daily.main(["--output-dir", str(tmp_path / "d2")]) == 1
    assert len(calls) == 1


def test_two_timeouts_in_a_row_still_fail_the_pair_and_exit_1(tmp_path, monkeypatch):
    import ssl
    from urllib.error import URLError
    calls = []

    def dead(url):
        calls.append(url)
        raise URLError(ssl.SSLError("_ssl.c:994: The handshake operation timed out"))
    monkeypatch.setattr(grading, "fetch_json", dead)
    out = tmp_path / "daily"
    assert daily.main(["--output-dir", str(out), "--only", "nyc:temperature_2m"]) == 1
    assert len(calls) == 2
    assert not json.loads((out / "runs.jsonl").read_text())["pairs"]["nyc:temperature_2m"]["ok"]


def frozen_clock(monkeypatch, iso):
    from datetime import datetime as real_datetime

    class Frozen(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime.fromisoformat(iso).astimezone(tz)
    monkeypatch.setattr(daily, "datetime", Frozen)


def test_skip_done_keys_on_what_was_covered_not_on_the_utc_date(tmp_path, monkeypatch):
    monkeypatch.setattr(grading, "fetch_json", mock_provider)
    out = tmp_path / "daily"
    # 01:00 UTC: New York and Vail are still on Nov 21 (yesterday Nov 20); the Alps on Nov 22
    frozen_clock(monkeypatch, "2026-11-22T01:00:00+00:00")
    assert daily.main(["--output-dir", str(out), "--skip-done"]) == 0
    first = json.loads((out / "runs.jsonl").read_text().splitlines()[0])
    assert first["pairs"]["nyc:snowfall"]["end"] == "2026-11-20"
    assert first["pairs"]["zermatt:snowfall"]["end"] == "2026-11-21"
    receipts = len(list((out / "raw" / "daily-inputs").glob("*.json.gz")))

    # a second slot an hour later finds nothing new: no log line, no receipt, no subject
    frozen_clock(monkeypatch, "2026-11-22T02:00:00+00:00")
    subject = tmp_path / "subject.txt"
    assert daily.main(["--output-dir", str(out), "--skip-done", "--subject-file", str(subject)]) == 0
    assert len((out / "runs.jsonl").read_text().splitlines()) == 1
    assert len(list((out / "raw" / "daily-inputs").glob("*.json.gz"))) == receipts
    assert not subject.exists()

    # 21:00 UTC the same day: only New York and Vail have a new complete day
    frozen_clock(monkeypatch, "2026-11-22T21:00:00+00:00")
    assert daily.main(["--output-dir", str(out), "--skip-done", "--subject-file", str(subject)]) == 0
    third = json.loads((out / "runs.jsonl").read_text().splitlines()[1])
    assert sorted(third["pairs"]) == ["nyc:snowfall", "nyc:temperature_2m", "vail:snowfall", "vail:temperature_2m"]
    assert subject.read_text().splitlines()[0] == "grade: 2026-11-22 (4 of 4 ok)"
    latest = (out / "LATEST.md").read_text()
    assert latest.count("## ") == 10, "LATEST.md keeps every pair, carrying the ones graded earlier"
    assert "Graded by an earlier run" in latest


def test_receipt_records_the_slot_and_how_late_the_run_started(tmp_path, monkeypatch):
    monkeypatch.setattr(grading, "fetch_json", mock_provider)
    monkeypatch.setenv("GRADE_EVENT", "schedule")
    monkeypatch.setenv("GRADE_SCHEDULE", "23 13 * * *")
    frozen_clock(monkeypatch, "2026-12-04T21:31:54+00:00")
    out = tmp_path / "daily"
    subject = tmp_path / "subject.txt"
    assert daily.main(["--output-dir", str(out), "--only", "nyc:temperature_2m",
                       "--subject-file", str(subject)]) == 0
    run = json.loads((out / "runs.jsonl").read_text())
    assert run["trigger"] == "schedule"
    assert run["scheduled_utc"] == "2026-12-04T13:23:00+00:00"
    assert run["delay_minutes"] == 488 and run["late"] is True
    assert "8.1 h after its 13:23 UTC slot (late)" in (out / "LATEST.md").read_text()
    body = subject.read_text().splitlines()
    assert body[0] == "grade: 2026-12-04 (1 of 1 ok)" and body[1] == ""
    assert "(late)" in body[2] and body[3].startswith("nyc:temperature_2m: ")


def test_slot_of_takes_the_latest_firing_at_or_before_the_start():
    from datetime import datetime as dt
    s = daily.slot_of(dt.fromisoformat("2026-12-05T01:56:20+00:00"), "23 19 * * *")
    assert s["scheduled_utc"] == "2026-12-04T19:23:00+00:00" and s["delay_minutes"] == 393
    s = daily.slot_of(dt.fromisoformat("2026-12-03T13:40:00+00:00"), "23 13 * * *")
    assert s["delay_minutes"] == 17 and s["late"] is False
    assert daily.slot_of(dt.fromisoformat("2026-12-03T13:40:00+00:00"), None) == {}
