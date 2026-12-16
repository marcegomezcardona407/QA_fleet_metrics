# QA_fleet_metrics

QA toolkit for a fleet of last-mile delivery robots: reliability and autonomy metrics from fleet telemetry, release reports in PDF, and GitHub automation for pull-request hygiene.

It runs against telemetry in BigQuery, or against two CSV files, such as the ones exported by the [fleet simulator](#metrics-from-csv-files-fleet-simulator), so every report can be reproduced without access to a production database.

---

## What it measures (Autonomy Trial metrics)

| Metric | Definition |
|--------|------------|
| Autonomy rate | Distance travelled in `Autonomy_Navigating` ÷ total distance, per robot |
| Distance per intervention | Autonomous metres ÷ intervention events (remote operator takes over) |
| Distance per crossing | Autonomous metres ÷ street-crossing events |
| MTBF | Hours of recorded operation ÷ resource failures (RAM, CPU, dead node) |
| MTBF in autonomy | Hours in `Autonomy_Navigating` ÷ the same failures |
| CPU while moving | Average CPU usage while the robot navigates autonomously |
| Top dead nodes | Software nodes that crash most often, from failure events |

**Total duration is not wall-clock:** it is the sum of `duration_s` of the state rows whose timestamp falls in the window, so gaps in the data make it shorter than "end minus start".

---

## Setup

```bash
git clone https://github.com/marcegomezcardona407/QA_fleet_metrics.git
cd QA_fleet_metrics
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill it in
```

BigQuery credentials (one of the two):

- `export GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account.json`
- or `gcloud auth application-default login`

Where the telemetry lives is configured in `.env` (see [Environment variables](#environment-variables)); the queries are written with placeholders that `fleet_metrics/config.py` fills in.

An optional Dev Container is included: Command Palette → "Dev Containers: Reopen in Container".

---

## Single metrics

Each metric has a CLI wrapper in `scripts/` and a function in `fleet_metrics.metrics`. Without arguments the CLI asks for robot IDs and the time window.

```bash
python scripts/run_autonomy_rate.py --robots "R1,R2" --start "2026-04-07 08:00:00" --end "2026-04-07 15:00:00" -o out/autonomy_rate.csv
python scripts/run_distance_per_intervention.py --robots "R1" --start "..." --end "..."
python scripts/run_distance_per_crossing.py --robots "R1" --start "..." --end "..."
python scripts/run_mtbf.py --robots "R1" --start "..." --end "..."
python scripts/run_mtbf_autonomy.py --robots "R1" --start "..." --end "..." --verbose
python scripts/run_cpu_while_moving.py --robots "R1" --start "..." --end "..."
python scripts/run_top_dead_nodes.py --robots "R1" --start "..." --end "..." --top 20
```

From code:

```python
from fleet_metrics.metrics.autonomy_distance_rate import get_autonomy_rate

df = get_autonomy_rate(
    robot_ids=["R1", "R2"],
    start_datetime="2026-04-07 08:00:00",
    end_datetime="2026-04-07 15:00:00",
)
# columns: robot_id, autonomy_distance, total_distance, autonomy_rate_pct
```

Time windows are interpreted in **America/Bogota**. Allow 15–30 minutes after `--end` before expecting complete rows: very short windows can look empty while ingestion catches up.

---

## All metrics in one command

One BigQuery pass for every metric.

```bash
# CSV
python scripts/run_all_metrics.py --robots R1 --start "2026-04-07 12:30:00" --end "2026-04-07 14:00:00" -o out/all_metrics.csv

# PDF: landscape scorecard, top dead nodes per robot, failure breakdown
python scripts/run_all_metrics_to_pdf.py --robots R1,R2 --start "2026-04-07 12:30:00" --end "2026-04-07 14:00:00" -o out/all_metrics.pdf
```

Intervention, crossing and failure event ids are defined in `fleet_metrics/metrics/distance_per_intervention.py`, `distance_per_crossing.py` and `mtbf.py`.

---

## Metrics from CSV files (fleet simulator)

`scripts/run_metrics_from_csv.py` builds the same PDF **without BigQuery**, from two CSV files:

| File | Columns |
|------|---------|
| `robot_state_events.csv` | `robot_id, event_timestamp, state, duration_s, distance_m, cpu_pct` |
| `bot_events.csv` | `robot_id, event_timestamp, event_id, data` (JSON text) |

The fleet simulator exports both files from its **Generar reporte** dialog. Its event ids (`INT*` interventions, `CRS*` crossings, `FAIL01-04` failures with the dead node in `data.node`) are mapped in `fleet_metrics/csv_source.py` next to the telemetry ids, so a BigQuery export with the same columns works too.

```bash
# every robot and the whole time range in the files
python scripts/run_metrics_from_csv.py --dir ~/Downloads -o out/metrics_sim.pdf --csv-out out/metrics_sim.csv

# a subset and a window
python scripts/run_metrics_from_csv.py \
  --states robot_state_events.csv --events bot_events.csv \
  --robots RB-101,RB-102 --start "2026-12-15 10:30:00" --end "2026-12-15 12:00:00"
```

Same formulas as the BigQuery scripts; on three simulated hours the results match the simulator's own numbers.

---

## Interactive dashboard

`dashboard/` is a Tableau-style front end in plain JavaScript ([ECharts](https://echarts.apache.org/) + [PapaParse](https://www.papaparse.com/)) over the same two CSV files:

- **Cross-filtering:** click a robot, a state, an event type or a failing node and every chart, KPI and table filters to it; active filters show as removable chips.
- **Time window and comparison:** pick a window on the timeline, or switch on *Comparar periodos* to set periods A and B and see each KPI's change (better or worse) and a robot-by-robot comparison.
- **Your own charts:** choose a metric, a grouping (robot, hour, state, event type), a chart type and a sort order; the layout is remembered in the browser.
- **Export:** every chart as PNG or as a table, and the filtered rows as CSV.
- **Your data:** *Cargar CSV* loads your own `robot_state_events.csv` and `bot_events.csv`; the KPIs use the same formulas as `fleet_metrics/csv_source.py`.

It ships with 8 simulated hours for 10 robots, in which a new software version starts at 14:30.

```bash
python3 -m http.server 8000   # from the repository root
# open http://localhost:8000/dashboard/
```

To publish it, enable GitHub Pages (Settings → Pages → Deploy from branch `main`, folder `/`) and open `https://<user>.github.io/QA_fleet_metrics/dashboard/`.

---

## Release report PDF

`scripts/run_release_report.py` writes an English cover page (merged PR count, closed issue count, up to four summary bullets from closed-issue titles, numbered PRs and issues) and can append the metrics tables.

```bash
# metrics from BigQuery
python scripts/run_release_report.py --no-prompt \
  --start 2026-04-07 --end 2026-04-07 --title "Release April 7, 2026" \
  --robots R1 --metrics-start "2026-04-07 12:30:00" --metrics-end "2026-04-07 14:00:00" \
  -o out/release.pdf

# metrics from the simulator's CSV files
python scripts/run_release_report.py --no-prompt \
  --start 2026-12-01 --end 2026-12-15 --title "Release demo" \
  --metrics-csv-dir ~/Downloads -o out/release_demo.pdf
```

Without `--no-prompt` and `--robots`, it asks in the terminal whether to attach the metrics.

---

## GitHub QA tools

Both read the repository to audit from `QA_TARGET_REPO` (or `--repo owner/name`) and the token from `GITHUB_TOKEN` / `GH_TOKEN` in `.env`.

### PRs ready to test without a tech check

Lists open PRs labelled `state_ready_to_test` that lack `state_tech_check`, with their reviewers, and can post the list to Slack (`SLACK_BOT_TOKEN` + `SLACK_CHANNEL`, or `SLACK_WEBHOOK_URL`).

Reviewer display names come from a local `reviewers.json` (not committed; copy `reviewers.example.json`).

```bash
python qa_tools/pr_missing_state_tech_check.py

# daily at 09:00
0 9 * * * cd /path/to/QA_fleet_metrics && .venv/bin/python qa_tools/pr_missing_state_tech_check.py
```

### Merged PRs and closed issues in a date range

```bash
python qa_tools/prs_merged_issues_closed.py --start 2026-03-16 --end 2026-03-26 -o titles   # or text | csv
```

---

## Environment variables

| Variable | Used for |
|----------|----------|
| `GOOGLE_CLOUD_PROJECT` | BigQuery project (default: the one your credentials use) |
| `FLEET_BQ_DATASET` | Dataset with the telemetry tables (default `telemetry`) |
| `FLEET_ROBOT_COLUMN` | Column that holds the robot id (default `robot_id`) |
| `FLEET_ROBOT_ID_PREFIX` | Prefix some tables add to the robot id (default none) |
| `GOOGLE_APPLICATION_CREDENTIALS` | Service-account key, or use `gcloud auth application-default login` |
| `QA_TARGET_REPO` | GitHub repository the QA tools audit (`owner/name`) |
| `GITHUB_TOKEN` / `GH_TOKEN` | GitHub tools and release report |
| `QA_EXCLUDE_REVIEWERS`, `QA_REVIEWERS_FILE` | Tech check: logins to skip, path to the reviewer names file |
| `SLACK_BOT_TOKEN`, `SLACK_CHANNEL`, `SLACK_WEBHOOK_URL` | Tech check notifications (optional) |

Copy `.env.example` to `.env`; never commit `.env` or `reviewers.json`.

---

## Repository layout

| Path | Purpose |
|------|---------|
| `fleet_metrics/metrics/` | Metric implementations (SQL + pandas) |
| `fleet_metrics/config.py` | Where the telemetry lives, from environment variables |
| `fleet_metrics/csv_source.py` | The same metrics computed from CSV files |
| `scripts/` | CLI wrappers, PDF export, release report |
| `qa_tools/` | GitHub QA scripts |
| `dashboard/` | Interactive dashboard (HTML + JavaScript) with sample data |
| `out/` | Default output folder (ignored by git) |
