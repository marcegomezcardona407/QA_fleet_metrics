"""Autonomy speed: distance in Autonomy_Navigating / time in Autonomy_Navigating (m/s)."""

from __future__ import annotations

import os

from google.cloud import bigquery
from fleet_metrics.config import sql
import pandas as pd

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None


def get_autonomy_speed(
    robot_ids: list[str],
    start_datetime: str,
    end_datetime: str,
    *,
    client: bigquery.Client | None = None,
) -> pd.DataFrame:
    """Autonomy speed per robot: distance while Autonomy_Navigating / time while Autonomy_Navigating.

    Args:
        robot_ids: List of robot IDs (__ROBOT__).
        start_datetime: Start datetime string (America/Bogota).
        end_datetime: End datetime string (America/Bogota).
        client: Optional BigQuery client.

    Returns:
        DataFrame: robot_id, autonomy_distance_m, autonomy_time_s, autonomy_speed_m_s.
    """
    if not robot_ids:
        return pd.DataFrame(
            columns=["robot_id", "autonomy_distance_m", "autonomy_time_s", "autonomy_speed_m_s"]
        )

    bq = client or bigquery.Client(project=BQ_PROJECT)

    query = """
    WITH base AS (
        SELECT
            __ROBOT__ AS robot_id,
            record.state_info.data.state AS state,
            record.state_info.data.distance_traveled AS distance,
            record.state_info.data.duration AS duration
        FROM `__DATASET__.robot_state_events`
        WHERE
            __ROBOT__ IN UNNEST(@robot_ids)
            AND TIMESTAMP_SECONDS(CAST(record.state_info.timestamp AS INT64))
                BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
                AND TIMESTAMP(@end_ts, "America/Bogota")
    )
    SELECT
        robot_id,
        SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance ELSE 0 END) AS autonomy_distance_m,
        SUM(CASE WHEN state = 'Autonomy_Navigating' THEN duration ELSE 0 END) AS autonomy_time_s,
        SAFE_DIVIDE(
            SUM(CASE WHEN state = 'Autonomy_Navigating' THEN distance ELSE 0 END),
            SUM(CASE WHEN state = 'Autonomy_Navigating' THEN duration ELSE 0 END)
        ) AS autonomy_speed_m_s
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
