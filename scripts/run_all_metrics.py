#!/usr/bin/env python3
"""Universal runner for Autonomy Trial metrics (single command).

It optimizes BigQuery usage by doing:
1) One query on `robot_state_events` for distances/durations.
2) One query on `bot_events` for intervention/crossing + failure counts.
3) One query on `resources_monitor_v2` (joined with `heartbeat_pulse`) for CPU while moving.

Then it computes derived metrics in pandas and prints one row per robot.
"""

from __future__ import annotations

import argparse
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=UserWarning, module="google.auth._default")
warnings.filterwarnings("ignore", category=UserWarning, module="google.cloud.bigquery.table")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from google.cloud import bigquery
from fleet_metrics.config import sql

from fleet_metrics.metrics.distance_per_crossing import (
    DEFAULT_EVENT_IDS as CROSSING_EVENT_IDS,
)
from fleet_metrics.metrics.distance_per_intervention import (
    DEFAULT_EVENT_IDS as INTERVENTION_EVENT_IDS,
)

from fleet_metrics.metrics.mtbf import MTBF_EVENT_IDS as FAILURE_EVENT_IDS


BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None


def _to_list(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def _norm_robot_ids(ids: list[str]) -> list[str]:
    """Strip + UPPER so BQ rows match CLI even if the robot id casing differs (e.g. r101 vs R101)."""
    return [x.strip().upper() for x in ids if x.strip()]


def main() -> None:
    p = argparse.ArgumentParser(description="Run all Autonomy Trial metrics (one command).")
    p.add_argument("--robots", required=True, help="Comma-separated robot IDs (e.g. R101,R102)")
    p.add_argument("--start", required=True, help="Start datetime (America/Bogota)")
    p.add_argument("--end", required=True, help="End datetime (America/Bogota)")
    p.add_argument("--min-speed", type=float, default=0.5, help="Min linear speed (m/s) for CPU while moving")
    p.add_argument(
        "-o",
        "--output",
        default=None,
        help="Optional CSV output path (e.g. out/dc_all_metrics.csv). If omitted, prints to terminal.",
    )
    args = p.parse_args()

    robot_ids = _norm_robot_ids(_to_list(args.robots))
    if not robot_ids:
        print("No robot IDs.", file=sys.stderr)
        sys.exit(1)

    bq = bigquery.Client(project=BQ_PROJECT)

    # --- Query 1: robot_state_events aggregates (distances, autonomy time/speed, total duration) ---
    query1 = """
    WITH base AS (
      SELECT
        TRIM(UPPER(__ROBOT__)) AS robot_id,
        record.state_info.data.state AS state,
        record.state_info.data.distance_traveled AS distance_m,
        record.state_info.data.duration AS duration_s
      FROM `__DATASET__.robot_state_events`
      WHERE
        TRIM(UPPER(__ROBOT__)) IN UNNEST(@robot_ids)
        AND TIMESTAMP_SECONDS(CAST(record.state_info.timestamp AS INT64))
            BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
            AND TIMESTAMP(@end_ts, "America/Bogota")
    )
    SELECT
      robot_id,
      SUM(distance_m) AS total_distance_m,
      SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance_m ELSE 0 END) AS autonomy_distance_m,
      SUM(CASE WHEN state = 'Autonomy_Navigating' THEN duration_s ELSE 0 END) AS autonomy_time_s,
      SAFE_DIVIDE(
        SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance_m ELSE 0 END),
        SUM(CASE WHEN state = 'Autonomy_Navigating' THEN duration_s ELSE 0 END)
      ) AS autonomy_speed_m_s,
      SAFE_DIVIDE(
        SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance_m ELSE 0 END),
        SUM(distance_m)
      ) * 100.0 AS autonomy_rate_pct,
      SUM(duration_s) / 3600.0 AS total_duration_hours
    FROM base
    GROUP BY robot_id
    """

    # --- Query 2: bot_events counts (intervention/crossing + MTBF failure event counts) ---
    query2 = """
    SELECT
      TRIM(UPPER(__ROBOT__)) AS robot_id,
      SUM(CASE WHEN record.event_info.`data`.event_id IN UNNEST(@intervention_event_ids) THEN 1 ELSE 0 END)
        AS intervention_count,
      SUM(CASE WHEN record.event_info.`data`.event_id IN UNNEST(@crossing_event_ids) THEN 1 ELSE 0 END)
        AS crossing_count,
      SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC01' THEN 1 ELSE 0 END) AS killed_ram,
      SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC02' THEN 1 ELSE 0 END) AS killed_cpu_max,
      SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC06' THEN 1 ELSE 0 END) AS node_died,
      SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC07' THEN 1 ELSE 0 END) AS killed_cpu_min
    FROM `__DATASET__.bot_events`
    WHERE
      TRIM(UPPER(__ROBOT__)) IN UNNEST(@robot_ids)
      AND TIMESTAMP_SECONDS(CAST(timestamp AS INT64))
          BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
          AND TIMESTAMP(@end_ts, "America/Bogota")
    GROUP BY robot_id
    """

    # --- Query 3: CPU while Autonomy_Navigating (promedio de cpu_usage sin depender de speed/heartbeat) ---
    # Definición: `record.state_monitor.current_state = 'Autonomy_Navigating'`
    query3 = """
    WITH resource_monitor AS (
      SELECT
        TRIM(UPPER(__ROBOT__)) AS robot_id,
        record.results_rsrc_monitor.`data`.general_stats.cpu_usage AS cpu_usage
      FROM `__DATASET__.resources_monitor_v2`
      WHERE
        TRIM(UPPER(__ROBOT__)) IN UNNEST(@robot_ids)
        AND record.state_monitor.current_state = 'Autonomy_Navigating'
        AND timestamp BETWEEN
          UNIX_SECONDS(TIMESTAMP(@start_ts, "America/Bogota"))
          AND UNIX_SECONDS(TIMESTAMP(@end_ts, "America/Bogota"))
    )
    SELECT
      robot_id,
      AVG(cpu_usage) AS cpu_while_moving_avg_pct,
      COUNT(*) AS cpu_while_moving_samples
    FROM resource_monitor
    GROUP BY robot_id
    ORDER BY robot_id
    """

    start_ts_param = bigquery.ScalarQueryParameter("start_ts", "STRING", args.start)
    end_ts_param = bigquery.ScalarQueryParameter("end_ts", "STRING", args.end)

    # Query jobs
    job_config1 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robot_ids),
            start_ts_param,
            end_ts_param,
        ]
    )
    df1 = bq.query(sql(query1), job_config=job_config1).result().to_dataframe(create_bqstorage_client=False)

    job_config2 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robot_ids),
            start_ts_param,
            end_ts_param,
            bigquery.ArrayQueryParameter("intervention_event_ids", "STRING", INTERVENTION_EVENT_IDS),
            bigquery.ArrayQueryParameter("crossing_event_ids", "STRING", CROSSING_EVENT_IDS),
        ]
    )
    df2 = bq.query(sql(query2), job_config=job_config2).result().to_dataframe(create_bqstorage_client=False)

    job_config3 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robot_ids),
            start_ts_param,
            end_ts_param,
            bigquery.ScalarQueryParameter("min_speed", "FLOAT64", float(args.min_speed)),
        ]
    )
    df3 = bq.query(sql(query3), job_config=job_config3).result().to_dataframe(create_bqstorage_client=False)

    # Ensure all robots appear at least once
    df = pd.DataFrame({"robot_id": robot_ids})
    if not df1.empty:
        df = df.merge(df1, on="robot_id", how="left")
    if not df2.empty:
        df = df.merge(df2, on="robot_id", how="left")
    if not df3.empty:
        df = df.merge(df3, on="robot_id", how="left")

    # Fill missing counts with 0 (avoid NaN in divisions / scalar .get sums)
    for c in ["intervention_count", "crossing_count", "killed_ram", "killed_cpu_max", "node_died", "killed_cpu_min"]:
        if c not in df.columns:
            df[c] = 0
        else:
            df[c] = df[c].fillna(0).astype(int)

    # Derived DC metrics in pandas
    df["distance_per_intervention_m"] = df.apply(
        lambda r: (r["autonomy_distance_m"] / r["intervention_count"])
        if r.get("intervention_count", 0) and pd.notna(r.get("intervention_count", 0))
        else pd.NA,
        axis=1,
    )
    df["distance_per_crossing_m"] = df.apply(
        lambda r: (r["autonomy_distance_m"] / r["crossing_count"])
        if r.get("crossing_count", 0) and pd.notna(r.get("crossing_count", 0))
        else pd.NA,
        axis=1,
    )

    df["failure_count"] = (
        df["killed_ram"] + df["killed_cpu_max"] + df["node_died"] + df["killed_cpu_min"]
    ).astype(int)

    df["mtbf_hours"] = df.apply(
        lambda r: (r["total_duration_hours"] / r["failure_count"])
        if r["failure_count"] > 0 and pd.notna(r.get("total_duration_hours", None))
        else pd.NA,
        axis=1,
    )

    # MTBF in autonomy: only autonomy duration as operating time.
    df["mtbf_autonomy_hours"] = df.apply(
        lambda r: ((r["autonomy_time_s"] / 3600.0) / r["failure_count"])
        if r["failure_count"] > 0 and pd.notna(r.get("autonomy_time_s", None))
        else pd.NA,
        axis=1,
    )

    # Output columns in a stable order
    out_cols = [
        "robot_id",
        "autonomy_rate_pct",
        "autonomy_distance_m",
        "total_distance_m",
        "autonomy_speed_m_s",
        "intervention_count",
        "distance_per_intervention_m",
        "crossing_count",
        "distance_per_crossing_m",
        "cpu_while_moving_avg_pct",
        "cpu_while_moving_samples",
        "total_duration_hours",
        "failure_count",
        "mtbf_autonomy_hours",
        "mtbf_hours",
    ]
    for c in out_cols:
        if c not in df.columns:
            df[c] = pd.NA

    df = df[out_cols].sort_values("robot_id")

    # Pretty rounding for terminal readability
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out_path, index=False)
        print(f"Wrote {len(df)} rows to {out_path}")
    else:
        with pd.option_context("display.max_columns", None):
            print(df.to_string(index=False))


if __name__ == "__main__":
    main()

