"""Autonomy rate metric: fraction of distance in Autonomy_Navigating vs total."""

from __future__ import annotations

import os

from google.cloud import bigquery
from fleet_metrics.config import sql
import pandas as pd

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None


def get_autonomy_rate(
    robot_ids: list[str],
    start_datetime: str,
    end_datetime: str,
    *,
    client: bigquery.Client | None = None,
) -> pd.DataFrame:
    """Compute autonomy rate per robot from robot_state_events (BigQuery).

    Args:
        robot_ids: List of robot IDs (__ROBOT__).
        start_datetime: Start datetime string (interpreted in America/Bogota).
        end_datetime: End datetime string (interpreted in America/Bogota).
        client: Optional BigQuery client (creates default if None).

    Returns:
        DataFrame with columns: robot_id, autonomy_distance, total_distance, autonomy_rate_pct.
        autonomy_rate_pct = % of distance in Autonomy_Navigating (0–100). Distances in meters.
    """
    if not robot_ids:
        return pd.DataFrame(
            columns=["robot_id", "autonomy_distance", "total_distance", "autonomy_rate_pct"]
        )

    bq = client or bigquery.Client(project=BQ_PROJECT)

    query = """
    WITH base AS (
        SELECT
            __ROBOT__ AS robot_id,
            record.state_info.data.state AS state,
            record.state_info.data.distance_traveled AS distance
        FROM `__DATASET__.robot_state_events`
        WHERE
            __ROBOT__ IN UNNEST(@robot_ids)
            AND TIMESTAMP_SECONDS(CAST(record.state_info.timestamp AS INT64))
                BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
                AND TIMESTAMP(@end_ts, "America/Bogota")
    )
    SELECT
        robot_id,
        SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance ELSE 0 END) AS autonomy_distance,
        SUM(distance) AS total_distance,
        SAFE_DIVIDE(
            SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance ELSE 0 END),
            SUM(distance)
        ) * 100 AS autonomy_rate_pct
    FROM base
    GROUP BY robot_id
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robot_ids),
            bigquery.ScalarQueryParameter("start_ts", "STRING", start_datetime),
            bigquery.ScalarQueryParameter("end_ts", "STRING", end_datetime),
        ]
    )

    return bq.query(sql(query), job_config=job_config).result().to_dataframe()
