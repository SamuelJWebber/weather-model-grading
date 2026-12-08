"""Daily Open-Meteo grading run (stdlib only).

Grades five locations x two variables over a 7-day window, saves each run's
input receipt (via grade.run_live), appends one line to runs.jsonl and rewrites
LATEST.md. Open-Meteo only: the NRCS, IEM and Single Runs routes stay manual.
A 403 or 429 stops the run; nothing is ever retried. Exit 0 only if every pair is ok.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wxgrade import grade as grading  # noqa: E402

LOCATIONS = ("nyc", "vail", "zermatt", "andermatt", "st_anton")
VARIABLES = ("temperature_2m", "snowfall")
PAST_DAYS = 7
SOURCE = ("Open-Meteo archive, a reanalysis; the newest days can be short-range "
          "forecast fill")
# The first runs (2026-11-29) lost whole pairs to TLS handshake timeouts after a burst of
# requests. So: a shorter timeout, a pause between requests, and ONE retry, for a
# handshake/connect timeout only. An HTTPError (403, 429...) is never retried.
REQUEST_TIMEOUT = 30
PAUSE_SECONDS = 1.0
RETRY_BACKOFF_SECONDS = 20.0
stats = {"retries": 0}


def is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, HTTPError):
        return False
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, TimeoutError) or "timed out" in str(reason)


def resilient(fetch):
    def wrapped(url):
        time.sleep(PAUSE_SECONDS)
        try:
            return fetch(url)
        except (URLError, TimeoutError) as exc:
            if not is_timeout(exc):
                raise
            stats["retries"] += 1
            time.sleep(RETRY_BACKOFF_SECONDS)
            return fetch(url)  # one retry only; a second failure propagates
    return wrapped


NO_SNOW = "no snow in the window; the scores carry no information"
# GitHub starts scheduled runs late (2 to 16 h, 2026-12-01 to 12-07) and skips some slots.
# Each run's receipt says which slot it served and how late it started; past this it is "late".
LATE_AFTER_MINUTES = 60


def slot_of(started: datetime, cron: str | None) -> dict:
    """The most recent firing of a daily cron ("M H * * *") at or before `started`.

    A run more than a day late is attributed to the latest slot, so the delay is a lower bound.
    """
    if not cron:
        return {}
    fields = cron.split()
    if len(fields) != 5 or fields[2:] != ["*", "*", "*"]:
        return {"scheduled_cron": cron}
    due = started.replace(hour=int(fields[1]), minute=int(fields[0]), second=0, microsecond=0)
    if due > started:
        due -= timedelta(days=1)
    delay = int((started - due).total_seconds() // 60)
    return {"scheduled_cron": cron, "scheduled_utc": due.isoformat(), "delay_minutes": delay,
            "late": delay > LATE_AFTER_MINUTES}


def current_end(location: str, now: datetime) -> str:
    """The newest complete local day for a location: what a run at `now` grades."""
    return grading.local_yesterday(grading.LOCATIONS[location]["tz"], now).isoformat()


def already_graded(out_dir: Path, now: datetime) -> set[str]:
    """Pairs whose newest complete local day was already graded ok by an earlier run.

    Keyed on what was covered, not on the run's UTC date: a late run grades what is new
    and nothing twice (on 2026-12-04/05 two runs both graded NYC and Vail to 12-03).
    """
    log = out_dir / "runs.jsonl"
    if not log.exists():
        return set()
    done = set()
    for line in log.read_text().splitlines():
        if not line.strip():
            continue
        for name, pair in json.loads(line).get("pairs", {}).items():
            if pair.get("ok") and pair.get("end") == current_end(name.split(":")[0], now):
                done.add(name)
    return done


def pair_name(location: str, variable: str) -> str:
    return f"{location}:{variable}"


def reduce_and_daily(variable: str) -> tuple[str, str]:
    if variable == "snowfall":
        return "sum", "snowfall_sum"
    return "max", f"{variable}_max"


def summary_path(out_dir: Path, location: str, variable: str, label: str,
                 now: datetime | None = None) -> Path:
    """Where run_live writes the summary (same naming as grade.run_live)."""
    tz = grading.LOCATIONS[location]["tz"]
    end = grading.local_yesterday(tz, now)
    tag = variable.replace("_2m", "").replace("_", "-")
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return out_dir / f"grading_{slug}_{tag}_{end.isoformat()}.json"


def run_pair(location: str, variable: str, out_dir: Path, now: datetime | None = None) -> dict:
    loc = grading.LOCATIONS[location]
    reduce, daily_var = reduce_and_daily(variable)
    rows = grading.run_live(loc["lat"], loc["lon"], PAST_DAYS, out_dir, variable=variable,
                            reduce=reduce, daily_var=daily_var, timezone=loc["tz"],
                            label=loc["label"], now=now)
    summary_file = summary_path(out_dir, location, variable, loc["label"], now)
    summary = json.loads(summary_file.read_text())
    receipt = summary["input_receipt"]["path"]
    ok = any((row["n"] or 0) >= 3 for row in rows)
    result = {"ok": ok, "error": None if ok else "no row has n >= 3", "receipt": receipt,
              "end": summary["actual_window"][1], "window": summary["actual_window"]}
    result["_summary"] = summary
    result["_summary_file"] = summary_file.name
    return result


def actuals_from_receipt(out_dir: Path, summary: dict) -> dict[str, float]:
    raw = gzip.decompress((out_dir / summary["input_receipt"]["path"]).read_bytes())
    receipt = json.loads(raw)
    return grading._daily_observations(receipt["observations"]["response"], summary["daily_variable"])


def table(summary: dict) -> list[str]:
    lines = ["| model | lead | n | MAE | persistence MAE |", "|---|---|---|---|---|"]
    for r in summary["rows"]:
        mae = "-" if r["mae"] is None else r["mae"]
        pmae = "-" if r["persistence_mae"] is None else r["persistence_mae"]
        lines.append(f"| {r['model']} | {r['lead_days']} | {r['n']} | {mae} | {pmae} |")
    return lines


def timing_line(started: datetime, slot: dict, trigger: str) -> str:
    line = f"Started {started.strftime('%Y-%m-%d %H:%M')} UTC ({trigger})"
    if "delay_minutes" in slot:
        due = slot["scheduled_utc"][11:16]
        hours = slot["delay_minutes"] / 60
        line += f", {hours:.1f} h after its {due} UTC slot" + (" (late)" if slot["late"] else "")
    return line + "."


def write_latest(out_dir: Path, results: dict, finished: str, timing: str = "") -> None:
    lines = ["# Latest daily grading run", "",
             f"Run finished {finished} UTC. Window: the last {PAST_DAYS} days, scored on paired dates.",
             f"Source of actuals: {SOURCE}.",
             "Forecasts: Open-Meteo Previous Runs API. Data: Open-Meteo, CC BY 4.0.", ""]
    if timing:
        lines[2:2] = [timing]
    for name, res in results.items():
        location, variable = name.split(":")
        label = grading.LOCATIONS[location]["label"]
        lines += [f"## {label}: {variable}", ""]
        summary = res.get("_summary")
        if summary is None:
            lines += [f"No result this run: {res['error']}", ""]
            continue
        start, end = summary["actual_window"]
        lines += [f"Actuals window: {start} to {end}."
                  + (" Graded by an earlier run; nothing newer was complete." if res.get("carried") else ""), ""]
        if variable == "snowfall":
            actuals = actuals_from_receipt(out_dir, summary)
            if actuals and all(v == 0 for v in actuals.values()):
                lines += [f"Note: {NO_SNOW}.", ""]
        lines += table(summary) + [""]
        if not res["ok"]:
            lines += [f"Not ok: {res['error']}", ""]
    (out_dir / "LATEST.md").write_text("\n".join(lines))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", help="limit to pairs, e.g. nyc:temperature_2m (comma separated)")
    parser.add_argument("--subject-file", type=Path, help="write the commit subject here")
    parser.add_argument("--output-dir", default="results/daily")
    parser.add_argument("--skip-done", action="store_true",
                        help="grade only pairs whose newest complete local day is not yet graded ok")
    args = parser.parse_args(argv)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    pairs = [pair_name(l, v) for l in LOCATIONS for v in VARIABLES]
    if args.only:
        wanted = [p.strip() for p in args.only.split(",")]
        unknown = [p for p in wanted if p not in pairs]
        if unknown:
            parser.error(f"unknown pair(s): {', '.join(unknown)}")
        pairs = [p for p in pairs if p in wanted]

    started = datetime.now(timezone.utc)
    trigger = os.environ.get("GRADE_EVENT") or "manual"
    slot = slot_of(started, os.environ.get("GRADE_SCHEDULE")) if trigger == "schedule" else {}
    timing = timing_line(started, slot, trigger)
    carried: dict[str, dict] = {}
    if args.skip_done:
        done = already_graded(out_dir, started)
        for name in [p for p in pairs if p in done]:
            location, variable = name.split(":")
            path = summary_path(out_dir, location, variable, grading.LOCATIONS[location]["label"], started)
            if path.exists():
                carried[name] = {"ok": True, "error": None, "carried": True,
                                 "_summary": json.loads(path.read_text())}
        pairs = [p for p in pairs if p not in done]
        if not pairs:
            print(f"{timing} Nothing new to grade: every pair's newest complete local day "
                  "is already graded ok. No commit.")
            return 0

    original_fetch, original_timeout = grading.fetch_json, grading.FETCH_TIMEOUT
    grading.fetch_json = resilient(original_fetch)
    grading.FETCH_TIMEOUT = REQUEST_TIMEOUT
    stats["retries"] = 0
    results: dict[str, dict] = {}
    stopped = False
    for name in pairs:
        if stopped:
            results[name] = {"ok": False, "error": "skipped: run stopped after a 403 or 429", "receipt": None}
            continue
        location, variable = name.split(":")
        try:
            results[name] = run_pair(location, variable, out_dir, started)
        except HTTPError as exc:
            results[name] = {"ok": False, "error": f"HTTP {exc.code}", "receipt": None}
            if exc.code in (403, 429):
                stopped = True
        except Exception as exc:  # one pair failing must not hide the others; never retried
            results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "receipt": None}

    finished = datetime.now(timezone.utc)
    grading.fetch_json, grading.FETCH_TIMEOUT = original_fetch, original_timeout
    with (out_dir / "runs.jsonl").open("a") as handle:
        handle.write(json.dumps({
            "start_utc": started.isoformat(), "finish_utc": finished.isoformat(),
            "timeout_retries": stats["retries"], "trigger": trigger, **slot,
            "pairs": {n: {k: r.get(k) for k in ("ok", "error", "receipt", "end", "window")}
                      for n, r in results.items()},
        }, sort_keys=True) + "\n")
    order = [pair_name(l, v) for l in LOCATIONS for v in VARIABLES]
    shown = {n: (results.get(n) or carried[n]) for n in order if n in results or n in carried}
    write_latest(out_dir, shown, finished.strftime("%Y-%m-%d %H:%M"), timing)
    n_ok = sum(1 for r in results.values() if r["ok"])
    if args.subject_file:
        # The subject stays "grade: <UTC date> (N of M ok)": job-status row gh-weather-grade reads it.
        body = [timing] + [f"{n}: {r['window'][0]} to {r['window'][1]}" if r.get("window")
                           else f"{n}: {r['error']}" for n, r in results.items()]
        args.subject_file.write_text(f"grade: {finished.date().isoformat()} ({n_ok} of {len(results)} ok)\n\n"
                                     + "\n".join(body) + "\n")
    print(f"{n_ok} of {len(results)} pairs ok" + ("; stopped on 403/429" if stopped else ""))
    return 0 if n_ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
