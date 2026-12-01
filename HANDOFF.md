# HANDOFF: weather-model-grading (2026-12-01, after WO-3 "Alps station truth")

Owner: Instinct. Rules: CLAUDE.md (mirrored in AGENTS.md). Branch `claude/work-orders-2026-11-29`
(not merged; merging needs Sam's yes). main has the daily run; its 2026-12-01 run went 10 of 10
(commit 4297e29).

## Read first: what WO-3 found

- **Station truth works for two of three sites.**
  - Zermatt (MeteoSwiss ZER) and Andermatt (ANT): manual new snow `hns000d0` plus automatic
    `tre200dx`.
  - St. Anton (GeoSphere 119): daily high only. Manual new snow is empty from 2026-11-19, so
    snowfall uses a depth-increase **proxy**, a lower bound (20 vs 33 cm measured at
    Andermatt). Details: docs/alps-station-truth.md.
- **The daily run's Alps snowfall "truth" is not station truth.** Over Nov 24–29 the Open-Meteo
  archive gave 8.8 / 6.6 / 14.4 cm; the stations gave 1 / 16 / 9 (proxy) cm. LATEST.md Alps
  snowfall scores need that caveat.
- **ECMWF IFS has no snowfall in the Previous Runs API** (all null in every receipt). The daily
  run has never scored ECMWF snowfall: every ECMWF snowfall row in LATEST.md has n = 0.
- **A receipt's newest hours are provisional.** Hours at or after the fetch time are not real
  lead-N forecasts (GFS lead 1 was revised by up to 9 °C). The daily run is unaffected, since it
  scores only up to local yesterday. alps.py drops those hours.
- **Open-Meteo answered 429** to this cloud session's first Previous Runs request (11:48 UTC).
  The leg was stopped, with no retry. It matches the Actions failures and points at
  shared-egress throttling. Forecasts for WO-3 were taken from the daily run's saved receipts
  instead, with no new forecast request.

## Result (retrospective, replayed offline)

- **Window.** 2026-11-23 to 2026-11-30, n = 6 to 8 days. Tables are in README "Alps station
  truth", generated from `results/grading_alps-*_2026-11-30.json`; a test keeps them equal.
- **Andermatt, the one event.** 16 cm observed on Nov 25–26. Forecast totals were 1.2 to
  6.3 cm for GFS, ICON and UKMO at leads 1, 3 and 5 (ICON lead 1 came closest).
- **Daily highs.** St. Anton runs warm in every model, by +1.0 to +3.2 °C. At Zermatt, ECMWF
  runs cold (−1.5 to −3.3 °C).
- **Uncertainty.** 90% bootstrap intervals overlap almost everywhere. Nothing is ranked yet.

## Waiting on Sam

1. **Merge** `claude/work-orders-2026-11-29` to main. Recommended: yes. It adds alps.py, its
   tests, the artifacts and the docs, and does not touch the workflow.
2. **Cadence for station pulls** (docs/alps-station-truth.md, "Proposal"):
   - A (recommended now): by hand, weekly, 5 requests.
   - B: 5 government requests a day inside the daily workflow. This is a new scheduled
     government pull and needs his yes.
3. **Earlier items, unchanged:**
   - Visibility: public since 2026-11-26; his 11-28 yes was for private backups.
   - The obslog pilot stays shelved: no NRCS rate guidance, no station tz metadata.

## Verified 2026-12-01 (Linux cloud, Python 3.13)

- `PYTHONPATH=. python -m pytest tests/ -q` -> `61 passed`: 45 before, plus 16 in
  tests/test_alps.py. These include a replay of the committed Alps receipt with urlopen patched
  to fail, and the README-equals-artifacts check.
- `PYTHONPATH=. python -m wxgrade.alps --replay results/raw/alps/receipt_b10e8a39....json`
  regrades and matches the saved files.
- Personal-data grep: clean. The User-Agent carries the repo URL, no email.

## How the Alps grading is built

- `wxgrade/alps.py`, stdlib only.
  - Parsers: MeteoSwiss OGD CSV (latin-1, ';', window-start stamps) and GeoSphere CSV (−1
    means zero only for snow and precipitation parameters, never for `tlmax`).
  - `window_aggregate` turns hourly UTC values into each station's window: sums use hour labels
    in (start, start+24], instants use [start, start+24).
  - `RawStore` saves raw bytes as `results/raw/alps/<sha256>.gz` before parsing.
  - `collect()` is the full live pull (MANUAL ONLY; stops on any HTTP error). It is
    fixture-proven only: its one live attempt hit the 429.
  - `receipt_from_saved()` builds a receipt from downloaded station files plus the daily run's
    receipts.
  - `replay()` regrades and checks the saved rows.
- **Contract evidence:** `results/contracts/alps/` holds the metadata files (gz, sha256, URL)
  and the label checks (MeteoSwiss stamps = window start: 76/76 ZER, 98/98 ANT).
- **Station files.** The station CSVs in the receipt were fetched 2026-12-01 11:42–11:44 UTC
  (exploratory pull). The live run's two Zermatt files were byte-identical to them.

## Request log, every 4xx (also in the docs)

- MeteoSwiss: 4 × 403 AccessDenied from wrong paths I built (missing station subfolder). One
  STAC lookup gave the right href, then 200. The loop should have stopped at the first.
- GeoSphere: 1 × 403, parameter name `tmax`; the right name is `tlmax`. Then 200.
- Open-Meteo Previous Runs: 1 × 429. Stopped.

## Other open findings (carried)

- The audit has been "queued" since 11-25 (docs/audit-2026-11-25.md); do it after visibility.
- The SNOTEL hourly offset is provisional (docs/tz-dependency-trace.md).
- ECMWF snow_depth is suspect at Copper and Stowe; storm samples are too small.
- Unverified: Open-Meteo free-tier behaviour for Actions and cloud IPs. Ask
  info@open-meteo.com if the 429s and timeouts persist; that would be a send in Sam's name, so
  it needs his yes.

## Next

1. On a merge yes: nothing else changes on main.
2. Each week (option A): pull the 5 station files by hand, then grade
   `receipt_from_saved(start, end, ...)` against all daily receipts. The window grows by one
   day per daily run.
3. Add an ECMWF precipitation pair, or find a model id with snowfall.
4. Add a caveat line to LATEST.md's Alps snowfall tables that the reanalysis disagrees with
   the stations. scripts/daily_grade.py writes that file, so this changes the daily-run code
   and should go with the merge.

## Parked

Branch `codex/paired-weather-persistence` (b7dba09): merged as PR #1 and kept. Leave it alone.
Links: todo IDEAS.md #33 "powder-call"; the "Weather grading" row in todo/research-data/README.md.
