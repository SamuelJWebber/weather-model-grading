# Alps station truth: feasibility, contract and first result (2026-12-01)

Work order WO-WEATHER-MODEL-GRADING-3. Labels: the result is **retrospective** and
**replayed offline**. The station files were **seen live** on 2026-12-01. Nothing here runs on
a schedule.

## Sources (step 1)

| Site | Source and dataset | Station | Coordinates, elevation | New snow | Daily high |
|---|---|---|---|---|---|
| Zermatt | MeteoSwiss open data: `ogd-nime` (manual) and `ogd-smn` (automatic) | ZER | 46.0293, 7.7524, 1638 m | `hns000d0`, manual, cm | `tre200dx` |
| Andermatt | same | ANT | 46.6309, 8.5806, 1435 m | `hns000d0` | `tre200dx` |
| St. Anton | GeoSphere Austria dataset API, `klima-v2-1d` | 119 (substation 14302) | 47.1314, 10.2667, 1304 m | **none usable** (see below) | `tlmax` |

- **Licence.** MeteoSwiss open data is CC BY 4.0, credited as "Source: MeteoSwiss". GeoSphere
  data is CC BY 4.0. Both are free, with no key.
- **Rate guidance.** MeteoSwiss gives no number; its terms forbid "excessive use in terms of
  access frequency or data volume". GeoSphere documents "5 requests per second and 240 requests
  per hour" and answers 429 above that.
- **Requests.** One at a time, with the User-Agent
  `weather-model-grading/0.3 (+https://github.com/SamuelJWebber/weather-model-grading)` and no
  browser string. alps.py waits 2 s before each request.
- **Andermatt alternative.** Gütsch (GUE, 2286 m) is automatic only and has no new snow.
- **St. Anton.** GeoSphere's manual new snow (`shneu_manu`) at station 119 is empty from
  2026-11-19. The neighbour Langen am Arlberg (14310) has a manual series, but it was rejected:
  - every value is flagged 0 ("ungeprüft", unchecked);
  - it reports 6.0 cm on three days running while the manual depth went 6, 6, 19;
  - its depth jumps a day before the automatic station next to it (14311).

  Galzig (14305, 2079 m) has no snow parameters. St. Anton's snowfall truth is therefore a
  **proxy**: max(0, depth(D+1) − depth(D)), using automatic depth `sh` at 06 UTC. It is a lower
  bound. At Andermatt over the same week the proxy found 20 cm against 33 cm measured; at
  Zermatt and St. Anton the two agree, but only on small totals.

## Measurement contract (step 2)

All times are UTC. Evidence is in `results/contracts/alps/`: the metadata files (gz) with their
sha256 and URL, plus `alps_contract_verdict_2026-12-01.json`.

| Quantity | Station day D | Forecast aggregation (`alps.WINDOWS`) |
|---|---|---|
| MeteoSwiss new snow | D 06:00 to D+1 06:00 | sum of hourly snowfall labelled (D 06:00, D+1 06:00] |
| MeteoSwiss daily max | D 00:00 to D 23:50 | max of hourly temperature, D 00:00 to 23:00 |
| GeoSphere `tlmax` | D−1 18:10 to D 18:00 | max of hourly temperature, D−1 19:00 to D 18:00 |
| GeoSphere depth proxy | 06:00 depth on D and D+1 | as for MeteoSwiss new snow |

- **Basis.** The metadata definitions ("Tagessumme 6 UTC - 6 UTC Folgetag"; "18:10 UTC Vortag -
  18:00 UTC aktueller Tag"), and the MeteoSwiss download page: "the time stamp defines the
  beginning of the interval".
- **Checked in the data.** The 0–0 UTC precipitation `rka150d0` on day D always fits inside
  `rre150d0`(D−1) + `rre150d0`(D) (76 of 76 wet days at ZER, 98 of 98 at ANT). It fits inside
  (D) + (D+1) on only 53 of 76 and 69 of 98 days. New snow of 5 cm or more on D is followed by a
  manual depth rise on the morning of D+1 on 10 of 12 days (ZER) and 22 of 24 (ANT). So the
  label is the window start.
- **Difference from grade.py.** `grade._daily_forecast` uses local calendar days. The stations
  do not, so alps.py aggregates hourly UTC forecasts into each station's own window.

## What failed, and what was done (every 4xx)

1. **MeteoSwiss, 4 × 403 S3 AccessDenied.** The cause was my wrong file paths: I left out the
   station subfolder. One STAC lookup (`/collections/ch.meteoschweiz.ogd-nime/items/zer`) gave the
   documented href, and the files then returned 200. My loop sent four guessed paths before
   checking the first status; it should have stopped after one.
2. **GeoSphere, 1 × 403** `"Violation for parameters: 'tmax, tmax_flag' not available"`. The
   parameter is named `tlmax`; one corrected request returned 200.
3. **Open-Meteo Previous Runs, HTTP 429 Too Many Requests** at the first request of the live run
   (11:48 UTC). The run had made three requests (elevation and two MeteoSwiss files). The leg
   was **stopped**, with no retry. This is the same host whose first request failed on the
   GitHub Actions runs (HANDOFF.md). It looks like a limit on shared cloud egress IPs, not our
   volume. Instead, the forecasts come from the daily run's already-saved receipts, so the
   grading made **no** new forecast request.

## Findings beyond the scores

- **The newest hours of a receipt are not real lead-N forecasts.** In the Nov 29 23:38 UTC
  receipt, GFS lead-1 temperature for Nov 30 afternoon sat flat near 3 °C. The Dec 1 receipt
  gives the same hours down to −5 °C, up to 9 °C apart. `alps.hourly_forecasts` drops hours at
  or after each fetch; 0 conflicts remain. The daily run is not affected, because it scores
  only days up to local yesterday.
- **ECMWF IFS snowfall is all null in the Previous Runs API.** `ecmwf_ifs025`
  `snowfall_previous_dayN` returns nulls in every receipt, so the daily run's Alps snowfall
  tables have never had an ECMWF row. A fix to look into: grade ECMWF precipitation, or check
  whether a different ECMWF model id carries snowfall.
- **The reanalysis used as daily truth disagrees with the stations.** Nov 24–29, archive vs
  station (approximate, since the archive uses local days):

  | Site | Archive | Station |
  |---|---|---|
  | Zermatt | 8.8 cm | 1 cm |
  | Andermatt | 6.6 cm | 16 cm |
  | St. Anton | 14.4 cm | 9 cm (proxy) |

  `results/daily/LATEST.md` Alps snowfall scores should be read with that in mind.

## Result

The tables are in README.md, "Alps station truth", generated from the artifacts (a test keeps
them equal).
- **Window and n.** 2026-11-23 to 2026-11-30, with n = 6 to 8 paired days. Most 90% intervals
  overlap.
- **Andermatt event.** 16 cm observed on Nov 25–26; every model forecast 1.2 to 6.3 cm.
- **St. Anton.** Daily highs biased warm in every model.
- **What it does not show.** It does not rank models, and a quiet window says nothing about
  storm skill.

## Proposal for Sam (step 6; not done)

Station truth needs its own pulls; forecasts can keep coming from the daily run's receipts.
Two options:

- **A. Manual, recommended for now.** About once a week, by hand, run 5 requests:
  - MeteoSwiss `ogd-nime` and `ogd-smn` "recent" files for ZER and ANT (4 files, about 70 kB);
  - GeoSphere `klima-v2-1d` for station 119 (1 request).

  Then regrade from the saved daily receipts with `receipt_from_saved`. This needs no Open-Meteo
  request and no schedule.
- **B. Daily, inside the existing workflow, only with Sam's yes.** The same 5 requests after
  the Open-Meteo pairs: 5 government requests a day, against GeoSphere's 240 an hour, and well
  inside MeteoSwiss's "no excessive use" (its files update once a day). This is a new
  scheduled pull from government sources, so it is Sam's call (CLAUDE.md rule 3).
- **Either way:**
  - Add a precipitation pair for ECMWF.
  - Keep the 7-day receipts: the station grading needs past_days ≥ 7 for lead-5 persistence.
  - The window grows by one day per daily run.
