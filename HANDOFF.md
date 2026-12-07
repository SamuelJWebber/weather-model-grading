# HANDOFF: weather-model-grading (2026-12-07, branch updated, daily receipts checked)

Owner: Instinct. Rules: CLAUDE.md (mirrored in AGENTS.md). Public repo.
Branch `claude/work-orders-2026-11-29` is pushed and **not merged**: merging needs Sam's yes.
It holds the Alps station-truth work (2026-12-01) plus, since 2026-12-07, main merged in and two fixes.

## Read first (2026-12-07)

- **main merged into the branch** (95d0e72, merge commit, no conflicts). main's 6 commits since the
  branch point are the bot's daily runs (2026-12-02 to 12-07) and touch only `results/daily/`.
- **Tests (2026-12-07, Windows, Python 3.12.10, venv from requirements.txt):**
  `PYTHONPATH=. python -m pytest tests/ -q` gives `64 passed`: 61 after the merge and 3 new.
  On Windows, install `tzdata` (requirements.txt lists it for win32); without it, 9 tests fail.
- **Fix 1 (1e7aa7f), `.gitattributes`:** `results/**` and `tests/fixtures/**` are `-text`. With
  `core.autocrlf=true`, the uncompressed Alps receipt was checked out with CRLF and failed its
  sha256 check (`test_committed_alps_artifacts_replay_offline`). The blobs are unchanged.
- **Fix 2 (a3a74a0), the daily run's dedupe and receipts.** See the next section.

## Daily run: the last seven receipts (checked 2026-12-07 23:00 UTC)

Slots are 13:23 and 19:23 UTC. "Late" is the time since the latest slot of either kind, so it is a
lower bound. "Covered" is the end of the actuals window: NYC and Vail, then the three Alps sites.

| UTC date | start (UTC) | late by at least | result | timeout retries | covered |
|---|---|---|---|---|---|
| 12-01 | 03:59 | 8.6 h | 10 of 10 | 26 | 11-29 / 11-30 |
| 12-02 | 11:53 | 16.5 h | 10 of 10 | 25 | 12-01 / 12-01 |
| 12-03 | 15:58 | 2.6 h | 10 of 10 | 0 | 12-02 / 12-02 |
| 12-04 | 21:32 | 2.1 h | 10 of 10 | 20 | 12-03 / 12-03 |
| 12-05 | 01:56 | 6.5 h | 10 of 10 | 26 | 12-03 again / 12-04 |
| 12-06 | 01:03 | 5.7 h | 10 of 10 | 32 | 12-04 / 12-05 |
| 12-07 | 01:19 | 5.9 h | 10 of 10 | 28 | 12-05 / 12-06 |

- All 70 receipts named in `runs.jsonl` exist and replay offline (`grade.replay_receipt`, 70/70).
- **Failures, by the rule that a late or empty run is a failure:**
  - Every run started late. Since 12-04 the pattern is about 8 h late for the 13:23 slot and about
    6 h for the 19:23 slot.
  - Nothing ran on 11-30 UTC. NYC and Vail never had 11-30 as an end date. Its days do sit
    inside later 7-day windows, so no actual went ungraded.
  - NYC and Vail to 12-03 were graded twice. Five runs (12-01 09:00, 12-02 15:41, 12-03 20:14,
    12-05 21:21, 12-06 21:22) graded nothing, because the old skip keyed on the run's UTC date.
  - The 12-07 13:23 slot had not started by 23:00 UTC.
- **Cause.** GitHub's scheduler, not this code. GitHub cron on this account starts 2–7 h late and
  drops slots (machine rules, 2026-11-16 to 11-22). Here the delays ran 2–16 h.
- **Fixed on the branch (a3a74a0), fixture-proven only.** It has not run on a runner, because
  schedules fire only on main and nothing was dispatched.
  - `--skip-done` grades only the pairs whose newest complete local day is not yet graded ok, so a
    late slot grades what is new and nothing twice.
  - Each `runs.jsonl` line now records `trigger`, `scheduled_utc`, `delay_minutes`, `late`
    (more than 60 min), and each pair's `end` and `window`. LATEST.md and the commit body say
    the same. The commit subject keeps its format, because job-status `gh-weather-grade` reads it.
  - After the merge, the first run re-grades all 10 pairs once: older lines have no `end`.
- **Not fixed: the start time itself.** The machine-wide remedy is a cloud routine that pushes a
  marker commit to start the workflow (as `sale-engine` has done since 2026-11-21). That is a new
  scheduled routine pushing to a public repo's main, so it needs Sam's yes.
- **Timeouts persist.** 6 of the 7 runs needed 20–32 handshake-timeout retries, about 20% of
  first requests. Every retry succeeded. Two timeouts in a row still fail the pair.

## Waiting on Sam

1. **Merge** `claude/work-orders-2026-11-29` to main. Recommended: yes. Since 2026-12-07 it also
   changes `.github/workflows/daily-grade.yml` (`--skip-done`, plus the slot passed in env).
2. **Punctual starts.** Should a cloud routine push a daily marker commit? Today the cron is late
   every day, but each run grades a 7-day window, so the lateness delays scores without losing them.
3. **Cadence for station pulls** (docs/alps-station-truth.md, "Proposal"). A, recommended: by
   hand, weekly, 5 requests. B: 5 government requests a day inside the daily workflow, which is a
   new scheduled government pull.
4. Visibility: public since 2026-11-26. His 11-28 yes was for private backups.
5. Asking info@open-meteo.com about the timeouts and the 429 would be a send in his name.

## Alps station truth (WO-3, 2026-12-01; retrospective, replayed offline)

- Zermatt (MeteoSwiss ZER) and Andermatt (ANT): manual new snow `hns000d0` and automatic
  `tre200dx`. St. Anton (GeoSphere 119): daily high only. Its manual new snow is empty from
  11-19, so snowfall uses a depth-increase **proxy**, a lower bound. See docs/alps-station-truth.md.
- The daily run's Alps snowfall "truth" is not station truth. Over Nov 24–29 the Open-Meteo
  archive gave 8.8 / 6.6 / 14.4 cm, and the stations gave 1 / 16 / 9 (proxy) cm.
- ECMWF IFS has no snowfall in the Previous Runs API (null in every receipt), so every ECMWF
  snowfall row has n = 0.
- A receipt's newest hours are provisional: hours at or after fetch time are not real lead-N
  values. The daily run scores only to local yesterday, so it is unaffected. alps.py drops them.
- Window 2026-11-23 to 11-30, n = 6–8 days. Andermatt's one event, 16 cm on Nov 25–26, was
  forecast at 1.2–6.3 cm. St. Anton runs warm in every model (+1.0 to +3.2 °C), and ECMWF runs
  cold at Zermatt (−1.5 to −3.3 °C). The 90% bootstrap intervals overlap: nothing is ranked yet.
- Verified 2026-12-01 (Linux cloud): 61 passed. `python -m wxgrade.alps --replay
  results/raw/alps/receipt_b10e8a39....json` matches the saved files. Personal-data grep was clean.

## How it is built

- `wxgrade/grade.py`: the entry point, `run_live`, `replay_receipt`, `local_yesterday`.
- `scripts/daily_grade.py`: 5 locations × (temperature_2m, snowfall), 7-day windows. Timeouts:
  30 s, a 1 s pause, and one retry for a handshake timeout only. A 403 or 429 stops the run.
- `wxgrade/alps.py` (stdlib):
  - MeteoSwiss and GeoSphere parsers, and `window_aggregate` for UTC windows.
  - `RawStore` writes `results/raw/alps/<sha256>.gz`.
  - `collect()` is the live pull: manual only, stops on any HTTP error, and is fixture-proven only.
  - `receipt_from_saved()` builds a receipt from saved station files; `replay()` regrades it.
- `results/daily/`:
  - `LATEST.md` and `runs.jsonl` (one line per run).
  - Summaries are `grading_<slug>_<var>_<end>.json`, and receipts are
    `raw/daily-inputs/<sha256>.json.gz`.
  - It grows about 120 kB a day; review the size in May.

## Request log, every 4xx (2026-12-01; also in the docs)

- MeteoSwiss: 4 × 403 from wrong paths that I built, then one STAC lookup and a 200. The loop should
  have stopped at the first 403.
- GeoSphere: 1 × 403 for parameter `tmax` (the right name is `tlmax`), then a 200.
- Open-Meteo Previous Runs: 1 × 429 from the cloud session. It stopped there, with no retry.

## Other open findings (carried)

- The audit has been "queued" since 11-25 (docs/audit-2026-11-25.md). Do it after the visibility
  decision.
- The SNOTEL hourly offset is provisional (docs/tz-dependency-trace.md). ECMWF snow_depth is
  suspect at Copper and Stowe.
- The obslog pilot stays shelved: there is no NRCS rate guidance and no station timezone metadata.

## Next

1. After a merge yes, watch the first two runs: each `runs.jsonl` line should carry
   `delay_minutes` and `end`, and the second slot should grade only what is new.
2. Each week (option A): pull the 5 station files by hand, then grade with `receipt_from_saved`.
3. Add an ECMWF precipitation pair, or find a model id with snowfall.
4. Add a caveat line to LATEST.md's Alps snowfall tables: the reanalysis disagrees with the
   stations.

## Parked

Branch `codex/paired-weather-persistence` (b7dba09): merged as PR #1 and kept. Leave it alone.
Links: todo IDEAS.md #33 "powder-call"; the "Weather grading" row in todo/research-data/README.md.
