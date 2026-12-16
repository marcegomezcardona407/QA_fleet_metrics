#!/usr/bin/env python3
"""Find nodes with most RSRC06 (node died) events in a time window."""

from __future__ import annotations

import argparse
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=UserWarning, module="google.auth._default")
warnings.filterwarnings("ignore", category=UserWarning, module="google.cloud.bigquery.table")

import pandas as pd
from google.cloud import bigquery

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fleet_metrics.config import sql


def _to_list(s: str | None) -> list[str]:
    if not s:
        return []
    return [x.strip().upper() for x in s.split(",") if x.strip()]


def main() -> None:
    p = argparse.ArgumentParser(
        description="Top nodes by RSRC06 (node died) count in a date range."
    )
    p.add_argument("--start", required=True, help='Start datetime, e.g. "2026-03-16 00:00:00"')
    p.add_argument("--end", required=True, help='End datetime, e.g. "2026-03-26 23:59:59"')
    p.add_argument("--robots", default=None, help="Optional comma-separated robot IDs (e.g. R101,R102)")
    p.add_argument("--top", type=int, default=20, help="Max rows to return (default: 20)")
    p.add_argument("-o", "--output", default=None, help="Optional CSV output path")
    args = p.parse_args()

    if args.top <= 0:
        print("--top must be > 0", file=sys.stderr)
        sys.exit(1)

    robot_ids = _to_list(args.robots)
    bq = bigquery.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT") or None)

    where_robot = ""
    query_params: list[bigquery.ScalarQueryParameter | bigquery.ArrayQueryParameter] = [
        bigquery.ScalarQueryParameter("start_ts", "STRING", args.start),
        bigquery.ScalarQueryParameter("end_ts", "STRING", args.end),
        bigquery.ScalarQueryParameter("top_n", "INT64", args.top),
    ]
    if robot_ids:
        where_robot = "AND TRIM(UPPER(__ROBOT__)) IN UNNEST(@robot_ids)"
        query_params.append(bigquery.ArrayQueryParameter("robot_ids", "STRING", robot_ids))

    query = f"""
    WITH node_died_events AS (
      SELECT
        TRIM(UPPER(__ROBOT__)) AS robot_id,
        TO_JSON_STRING(record.event_info.`data`) AS data_json
      FROM `__DATASET__.bot_events`
      WHERE
        record.event_info.`data`.event_id = 'RSRC06'
        {where_robot}
        AND TIMESTAMP_SECONDS(CAST(timestamp AS INT64))
            BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
            AND TIMESTAMP(@end_ts, "America/Bogota")
    ),
    normalized AS (
      SELECT
        robot_id,
        COALESCE(
          NULLIF(TRIM(JSON_VALUE(data_json, "$.node_name")), ""),
          NULLIF(TRIM(JSON_VALUE(data_json, "$.node")), ""),
          NULLIF(TRIM(JSON_VALUE(data_json, "$.name")), ""),
          NULLIF(TRIM(JSON_VALUE(data_json, "$.data")), ""),
          NULLIF(TRIM(JSON_VALUE(data_json, "$.dead_node")), ""),
          NULLIF(TRIM(JSON_VALUE(data_json, "$.node_died")), ""),
          "UNKNOWN_NODE"
        ) AS node_name,
        data_json
      FROM node_died_events
    )
    SELECT
      node_name,
      COUNT(*) AS node_died_count,
      COUNT(DISTINCT robot_id) AS robots_affected,
      ANY_VALUE(data_json) AS sample_payload
    FROM normalized
    GROUP BY node_name
    ORDER BY node_died_count DESC, node_name
    LIMIT @top_n
    """

    df = bq.query(
        sql(query),
        job_config=bigquery.QueryJobConfig(query_parameters=query_params),
    ).result().to_dataframe(create_bqstorage_client=False)

    if df.empty:
        print("No RSRC06 events found in that range.")
        return

    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out, index=False)
        print(f"Wrote {len(df)} rows to {out}")
        return

    with pd.option_context("display.max_columns", None, "display.width", 180):
        print(df.to_string(index=False))


if __name__ == "__main__":
    main()

