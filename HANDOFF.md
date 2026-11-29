# HANDOFF: weather-model-grading (2026-11-29, after WO-1 and WO-2)

Merged to main on 2026-11-29 with Sam's yes (fast-forward, 5723711). Owner: Instinct.
Rules: CLAUDE.md (mirrored in AGENTS.md).

## First run FAILED (read first)

Manual run 46320194957 (2026-11-29 22:52 to 23:04 UTC) scored 0 of 10: every pair died with
`URLError: _ssl.c:994: The handshake operation timed out` reaching Open-Meteo from the
Actions runner (basis: results/daily/runs.jsonl, commit ffeac21 "grade: 2026-11-29 (0 of 10 ok)").
Not a 403 or 429, so the script's stop rule did not fire; each pair waited out its 60 s timeouts.
Tests passed on the runner. Cause unknown: possibly Open-Meteo throttling shared Actions IPs
(it also answered my cloud session with "Daily API request limit exceeded"). Not retried.
Next: see whether the 13:23 UTC slot on 2026-11-30 does better. If it keeps failing, options are
a longer timeout, or running from another host. Do not hammer it. The job-status row will show red
until a good run lands.

## Waiting on Sam (first)

1. Done with Sam's yes: the merge, and the job-status row `gh-weather-grade` (job-status 11e4023;
   its 36 tests pass; the row is red until a run reads "N of N ok").
2. **Visibility.** Public since 2026-11-26 (about 15:53 ET). His 11-28 yes was for private
   backups. If it stays public, the run costs no Actions minutes and the status row needs no key.
   If it goes private: about 60 private minutes a month, and the status row needs a deploy key from Sam.
3. **Observation-log pilot** never started (last row results/raw/obslog/index.jsonl is
   2026-11-26 20:06 UTC). Both blockers stand: no NRCS request-rate guidance after the 403
   burst, and no station timezone metadata. Leave it shelved unless Sam wants to ask NRCS.

## Other open findings

- The audit has been "queued" since 11-25 (docs/audit-2026-11-25.md:7-8); do it after visibility.
- The SNOTEL hourly offset is provisional (docs/tz-dependency-trace.md).
- ECMWF snow_depth is suspect at Copper and Stowe; storm samples are too small.
- **St. Anton am Arlberg coordinates (47.13, 10.27) are unverified.** The Open-Meteo geocoder has
  no entry for it. Andermatt matched (geocoder 46.636, 8.594). The elevation API then answered
  "Daily API request limit exceeded", so I made no further request (no retry).
- The cloud sandbox has not made a live grading pull. The first real run is untested end to end:
  tests use a mock provider.
- Unverified: Open-Meteo free-tier limits for Actions IPs (about 130 requests per run).

## Parked

Branch `codex/paired-weather-persistence` (b7dba09): merged as PR #1, kept. Leave it alone.

## What this branch adds

- `wxgrade/grade.py`: `local_yesterday(timezone, now=None)`; `run_live(..., now=None)` uses it
  instead of `date.today()` (the old grade.py:228 bug). The same fix is in wxgrade/stations.py
  (New York days). LOCATIONS `andermatt` and `st_anton`. A personal comment and label removed.
- `scripts/daily_grade.py`: 5 locations (nyc, vail, zermatt, andermatt, st_anton) x
  (temperature_2m, snowfall), 7-day windows, `--only`, `--subject-file`, exit 1 unless all 10 ok.
  A 403 or 429 stops the run; nothing is retried.
- `.github/workflows/daily-grade.yml`: cron `23 13 * * *`, retry `23 19 * * *` (skipped if the
  bot already committed "grade: <UTC date> (N of N ok)"), and `workflow_dispatch`. It runs the
  tests first, then commits `results/daily` as weather-grade-bot. A cloud session could push
  the workflow file, so no `docs/proposed/` move was needed.
- `requirements.txt` (pytest; tzdata on Windows); `CLAUDE.md`, `AGENTS.md`, `HANDOFF.md`.

## results/daily layout and growth

- `LATEST.md`: one table per location and variable (model, lead, n, MAE, persistence MAE),
  the window, and the source note (Open-Meteo archive, a reanalysis; the newest days can be
  short-range forecast fill). All-zero snowfall windows say the scores carry no information.
- `runs.jsonl`: one JSON line per run (start, finish, each pair's ok, error, receipt).
- `grading_<slug>_<variable>_<date>.json` summaries and `raw/daily-inputs/<sha256>.json.gz`
  receipts (`--replay` reproduces them).
- Growth: about 120 kB a day (a 7-day pair is about 12 kB). Review in May.

## Verified 2026-11-29 (Linux cloud, Python 3.12)

- `PYTHONPATH=. python -m pytest tests/ -q` -> `42 passed` (38 original, 1 for
  `local_yesterday`, 3 for the daily script). Mock provider only; no live pull.
- `--replay` of the 2026-11-28 NYC receipt: 12 rows, exit 0.
- The personal-data grep is clean.

## Done after the merge yes (kept for reference)

1. `gh workflow run daily-grade.yml -R SamuelJWebber/weather-model-grading`, or wait for the next
   13:23 UTC slot (GitHub may start it hours late). Expect "grade: <date> (10 of 10 ok)".
2. Before the first bulk commit, confirm the repo is public and `results/daily` holds only
   Open-Meteo data, URLs and scores.
3. In job-status: `git pull --rebase origin main`, never edit README.md or state.json, add the
   `gh-weather-grade` row (kind commit, allowed_h 36, author weather-grade-bot), run its tests.
4. Instinct: `git pull --ff-only`; your 480c436 clone is behind.

## Next

Alps station truth (WO-3), then the audit once visibility is decided.
Links: todo IDEAS.md #33 "powder-call"; the "Weather grading" row in todo/research-data/README.md.
