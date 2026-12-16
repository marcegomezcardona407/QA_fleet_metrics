#!/usr/bin/env python3
"""Autonomy Trial metrics PDF from CSV files (no BigQuery needed).

Use it with the two tables exported by the fleet simulator, or with any export
that has the same columns (see fleet_metrics/csv_source.py).

Examples
--------
    python scripts/run_metrics_from_csv.py --dir ~/Downloads
    python scripts/run_metrics_from_csv.py \
        --states robot_state_events.csv --events bot_events.csv \
        --robots RB-101,RB-102 --start "2026-12-15 10:30:00" --end "2026-12-15 12:00:00" \
        -o out/dc_metrics_sim.pdf --csv-out out/dc_metrics_sim.csv
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fleet_metrics.csv_source import (  # noqa: E402
    FAIL_COL_LABELS,
    FAIL_OUT_COLS,
    compute_metrics,
    load_csvs,
    time_window,
)


def build_pdf(
    states_csv: Path,
    events_csv: Path,
    out_pdf: Path,
    robots: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    csv_out: Path | None = None,
    title: str = "Autonomy Trial Metrics (simulation)",
) -> Path:
    from scripts.run_all_metrics_to_pdf import OUT_COLS, _write_table_pdf

    states, events = load_csvs(states_csv, events_csv)
    df, df_nodes, df_fail, robot_list = compute_metrics(states, events, robots, start, end)
    if not robot_list:
        raise SystemExit("No robots found in the CSV files for that window.")
    w_start, w_end = time_window(states, events)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    if out_pdf.exists():
        out_pdf.unlink()
    _write_table_pdf(
        df[OUT_COLS],
        df_nodes=df_nodes,
        df_fail_counts=df_fail,
        generated_at=datetime.now().isoformat(timespec="seconds"),
        out_pdf=out_pdf,
        robots=robot_list,
        start=start or w_start,
        end=end or w_end,
        title=title,
        nodes_title="Top dead nodes - {robot}",
        fail_title="Failure events breakdown",
        fail_cols=FAIL_OUT_COLS,
        fail_labels=FAIL_COL_LABELS,
    )
    if csv_out:
        csv_out.parent.mkdir(parents=True, exist_ok=True)
        df[OUT_COLS].to_csv(csv_out, index=False)
    return out_pdf


def main() -> None:
    p = argparse.ArgumentParser(description="DC metrics PDF from robot_state_events.csv + bot_events.csv")
    p.add_argument("--dir", type=Path, help="Folder that holds robot_state_events.csv and bot_events.csv")
    p.add_argument("--states", type=Path, help="Path to robot_state_events.csv")
    p.add_argument("--events", type=Path, help="Path to bot_events.csv")
    p.add_argument("--robots", default="", help="Comma-separated robot IDs (default: every robot in the files)")
    p.add_argument("--start", default=None, help="Window start, e.g. '2026-12-15 10:30:00' (default: first row)")
    p.add_argument("--end", default=None, help="Window end (default: last row)")
    p.add_argument("-o", "--output", type=Path, default=Path("out/dc_metrics_sim.pdf"))
    p.add_argument("--csv-out", type=Path, default=None, help="Also write the metrics table as CSV")
    p.add_argument("--title", default="Autonomy Trial Metrics (simulation)")
    args = p.parse_args()

    states = args.states or (args.dir / "robot_state_events.csv" if args.dir else None)
    events = args.events or (args.dir / "bot_events.csv" if args.dir else None)
    if not states or not events:
        p.error("Pass --dir, or both --states and --events.")
    for f in (states, events):
        if not Path(f).expanduser().exists():
            p.error(f"File not found: {f}")

    robots = [r.strip().upper() for r in args.robots.split(",") if r.strip()] or None
    out = build_pdf(Path(states).expanduser(), Path(events).expanduser(), args.output.expanduser(),
                    robots, args.start, args.end, args.csv_out, args.title)
    print(f"Wrote PDF: {out}")
    if args.csv_out:
        print(f"Wrote CSV: {args.csv_out}")


if __name__ == "__main__":
    main()
