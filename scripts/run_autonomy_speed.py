#!/usr/bin/env python3
"""Run autonomy speed for Autonomy Trial: distance/time while Autonomy_Navigating (m/s)."""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

# Silenciar warnings de ADC sin quota project y de BigQuery Storage (REST fallback)
warnings.filterwarnings("ignore", category=UserWarning, module="google.auth._default")
warnings.filterwarnings("ignore", category=UserWarning, module="google.cloud.bigquery.table")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fleet_metrics.metrics.autonomy_speed import get_autonomy_speed


def _prompt() -> tuple[list[str], str, str]:
    print("--- Autonomy speed (America/Bogota) ---")
    robots_in = input("Robot ID(s), separados por coma: ").strip()
    fecha = input("Fecha (YYYY-MM-DD): ").strip()
    hora_ini = input("Hora inicial (HH:MM o HH:MM:SS): ").strip()
    hora_fin = input("Hora final (HH:MM o HH:MM:SS): ").strip()
    if not hora_ini.count(":"):
        hora_ini += ":00"
    if hora_ini.count(":") == 1:
        hora_ini += ":00"
    if not hora_fin.count(":"):
        hora_fin += ":00"
    if hora_fin.count(":") == 1:
        hora_fin += ":00"
    start = f"{fecha} {hora_ini}"
    end = f"{fecha} {hora_fin}"
    robot_ids = [r.strip() for r in robots_in.split(",") if r.strip()]
    return robot_ids, start, end


def main() -> None:
    p = argparse.ArgumentParser(
        description="Autonomy speed = distance in Autonomy_Navigating / time in Autonomy_Navigating (m/s)"
    )
    p.add_argument("--robots", default=None, help="Comma-separated robot IDs")
    p.add_argument("--start", default=None, help="Start datetime (America/Bogota)")
    p.add_argument("--end", default=None, help="End datetime (America/Bogota)")
    p.add_argument("-o", "--output", default=None, help="Output CSV path")
    args = p.parse_args()

    if args.robots is None or args.start is None or args.end is None:
        robot_ids, start, end = _prompt()
    else:
        robot_ids = [r.strip() for r in args.robots.split(",") if r.strip()]
        start, end = args.start, args.end

    if not robot_ids:
        print("No robot IDs.", file=sys.stderr)
        sys.exit(1)

    df = get_autonomy_speed(robot_ids, start, end)

    for i, row in df.iterrows():
        print()
        for col in df.columns:
            val = row[col]
            if isinstance(val, float):
                val = round(val, 4) if col == "autonomy_speed_m_s" else round(val, 2)
            print(f"  {col}: {val}")
    print()

    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(args.output, index=False)
        print(f"Wrote {len(df)} rows to {args.output}")


if __name__ == "__main__":
    main()
