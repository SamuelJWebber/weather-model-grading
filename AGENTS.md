> This file mirrors CLAUDE.md. Keep the two identical apart from this line.
# CLAUDE.md: weather-model-grading

Grades GFS, ECMWF IFS, ICON and UKMO forecasts (daily high, snowfall, snow depth)
against actuals. Read README.md ("Method", "Save and replay a daily grading run",
"Usage") and HANDOFF.md first.

## Rules

1. **Instinct owns the project.** It is a phone agent. Before any change, claim the
   task in TASK-REGISTRY or with an INBOX file in the Drive folder
   phone-agent-playbooks. End with a done file marked "for: instinct".
2. **Tests:** `PYTHONPATH=. python -m pytest tests/ -q`. Only stdlib and pytest.
   `unittest discover` finds 0 tests (pytest style). Tests never touch the network.
3. **Live pulls are run by hand,** except the daily Open-Meteo run
   (scripts/daily_grade.py, GitHub Actions). NRCS, IEM and Single Runs stay manual.
   A new cadence is a separate decision (scripts/observe_now.py:14).
4. **Sources.**
   - Open-Meteo: CC BY 4.0 (credit it); free for non-commercial use.
   - NRCS SNOTEL is a government source. Send a project User-Agent only, never a
     browser one. Set no polling cadence without documented NRCS guidance: rapid
     pulls drew a 403 burst on 2026-11-26.
   - IEM's daily.py documents a 2-second throttle.
   - On a 403 or 429, stop. Never work around a limit.
5. **Preserved artifacts are never rewritten.** Corrections go in a new artifact or
   a dated note. Live runs save their inputs, and `--replay` must reproduce them.
6. **Keep labels apart:** "replayed offline", "fixture-proven" and "seen live";
   retrospective and operational. A nominal lead is not an operational lead.
7. **Public repo.** No personal details, and nothing copied from Drive.
8. **Commit after each step.** End by rewriting HANDOFF.md (under 150 lines).
   Merging to main needs Sam's yes.

## Layout

- `wxgrade/`: grading code (`grade.py` is the entry point), SNOTEL, COOP, contracts.
- `tests/`: pytest suite with fixtures; `results/`: preserved artifacts and receipts.
- `docs/`: audit, observation-log pilot handoff, timezone dependency trace.

## Parked

Branch `codex/paired-weather-persistence` (b7dba09) is merged (PR #1) and kept. Leave
it alone.
