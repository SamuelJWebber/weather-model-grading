# HANDOFF: weather-model-grading (2026-11-29)

Branch `claude/work-orders-2026-11-29` (not merged; main is 4630aa7). Owner: Instinct.
Rules are in CLAUDE.md (mirrored in AGENTS.md).

## Open findings (first)

- **Visibility is undecided.** The repo has been public since 2026-11-26, about 15:53 ET
  (basis: LEDGER-instinct, 11-28 addendum). The 11-28 yes, relayed by Instinct, was for
  private backups. Visibility is Sam's call; nothing here changes it.
- **Audit never ran.** The independent reviewer audit has been "queued" since 11-25
  (docs/audit-2026-11-25.md:7-8). It matters most if the repo stays public.
- **Provisional SNOTEL hourly offset.** README SNOTEL hourly-timing statements carry a
  provisional caveat (docs/tz-dependency-trace.md).
- **Suspect ECMWF snow_depth** at Copper and Stowe
  (docs/ecmwf-snow-depth-characterization.md).
- **Storm samples are too small** to say anything about storm skill.
- **Machine-clock "yesterday".** `run_live` takes yesterday from the machine clock, not
  the location's (wxgrade/grade.py:228; same pattern at wxgrade/stations.py:109). On a
  UTC runner after 00:00 UTC it would score an unfinished New York day. It does no harm
  while nothing is scheduled. Not fixed on this branch yet (a later order does it).
- **Observation-log pilot never started.** It planned 14 days, 11-27 to 12-10, but the
  last row of results/raw/obslog/index.jsonl is 2026-11-26 20:06 UTC
  (docs/obslog-pilot-handoff.md). Both blockers stand: no documented NRCS request-rate
  guidance after the 403 burst, and no station timezone metadata.
- **No clock.** No workflow, no `.github/`, no job-status row. Live pulls are manual.

## Parked

Branch `codex/paired-weather-persistence` (b7dba09): PR #1's head, an ancestor of main.
Merged and kept (the research-data catalogue links it by SHA). Leave it alone.

## History and state

- main 4630aa7 is PR #1 (ChatGPT Codex), merged 2026-11-28 08:14 UTC: persistence scored
  on each model's own dates, and a SHA-256-named input receipt on every `--live` run
  (basis: git log, GitHub PR).
- Instinct built the repo 11-24 to 11-26 (first commit 070223f).
- Instinct re-cloned at 480c436 by 02:52 ET on 11-28, one merge behind. It reported
  36/36. 480c436 has 35 tests and main has 38 (basis: commit message; my runs).
- The 11-28 NYC receipt is checked in under results/nyc-temperature-receipt-2026-11-28/.

## Verified 2026-11-29 (Linux cloud, Python 3.12 venv)

- `PYTHONPATH=. python -m pytest tests/ -q` -> `38 passed`.
- `PYTHONPATH=. python -m wxgrade.grade --replay results/nyc-temperature-receipt-2026-11-28/raw/daily-inputs/fac15bad79a797547b2089eb1f32ef1da2cbc172bb122cd43d0998982c8c198e.json.gz`
  -> 12 rows, exit 0. This is replayed offline, fixture-proven. No live pull was made.
- A personal-data grep (names, travel wording) over .py/.md/.json is clean after this
  branch's edit to wxgrade/grade.py.

## Changed on this branch

- wxgrade/grade.py: neutral comment and Zermatt label (personal line removed).
- docs/tz-dependency-trace.md: dated note that the repo is public.
- CLAUDE.md, AGENTS.md, HANDOFF.md added.

## Next

1. The daily Open-Meteo run (fix the local "yesterday" first).
2. Alps station truth.
3. The audit, once Sam has decided visibility.

## Links

- todo IDEAS.md #33 "powder-call" and the "Weather grading" row in
  todo/research-data/README.md.
- Waiting on Sam: merge of this branch to main (yes needed); visibility; observation-log
  pilot (NRCS guidance request, or leave shelved).
