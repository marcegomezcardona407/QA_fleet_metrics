"""Distance per crossing: autonomy distance / count of crossing events (NAV236, NAV237, NAV238)."""

from __future__ import annotations

import os

from google.cloud import bigquery
from fleet_metrics.config import sql
import pandas as pd

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None

DEFAULT_EVENT_IDS = ["NAV236", "NAV237", "NAV238", 'NAV259']


def get_distance_per_crossing(
    robot_ids: list[str],
    start_datetime: str,
    end_datetime: str,
    *,
    event_ids: list[str] | None = None,
    client: bigquery.Client | None = None,
) -> pd.DataFrame:
    """Distance (Autonomy_Navigating) per crossing count (bot_events) per robot.

    Metric: autonomy_distance_m / crossing_count. Same data source as
    distance_per_intervention; crossings = event_id IN (NAV236, NAV237, NAV238).

    Args:
        robot_ids: List of robot IDs (__ROBOT__).
        start_datetime: Start datetime (America/Bogota).
        end_datetime: End datetime (America/Bogota).
        event_ids: Event IDs to count as crossings. Default: NAV236, NAV237, NAV238.
        client: Optional BigQuery client.

    Returns:
        DataFrame: robot_id, autonomy_distance_m, crossing_count,
        distance_per_crossing_m (null when crossing_count = 0).
    """
    if not robot_ids:
        return pd.DataFrame(
            columns=[
                "robot_id",
                "autonomy_distance_m",
                "crossing_count",
                "distance_per_crossing_m",
            ]
        )

    events = event_ids if event_ids is not None else DEFAULT_EVENT_IDS
    bq = client or bigquery.Client(project=BQ_PROJECT)

    query = """
    WITH autonomy_dist AS (
        SELECT
            __ROBOT__ AS robot_id,
            SUM(CASE WHEN record.state_info.data.state = 'Autonomy_Navigating'
                 THEN record.state_info.data.distance_traveled ELSE 0 END) AS autonomy_distance_m
        FROM `__DATASET__.robot_state_events`
        WHERE
            __ROBOT__ IN UNNEST(@robot_ids)
            AND TIMESTAMP_SECONDS(CAST(record.state_info.timestamp AS INT64))
                BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
                AND TIMESTAMP(@end_ts, "America/Bogota")
        GROUP BY robot_id
    ),
    crossing_counts AS (
        SELECT
            __ROBOT__ AS robot_id,
            COUNT(*) AS crossing_count
        FROM `__DATASET__.bot_events`
        WHERE
            __ROBOT__ IN UNNEST(@robot_ids)
            AND record.event_info.`data`.event_id IN UNNEST(@event_ids)
            AND TIMESTAMP_SECONDS(CAST(timestamp AS INT64))
                BETWEEN TIMESTAMP(@start_ts, "America/Bogota")
                AND TIMESTAMP(@end_ts, "America/Bogota")
        GROUP BY robot_id
    )
    SELECT
        COALESCE(a.robot_id, c.robot_id) AS robot_id,
        COALESCE(a.autonomy_distance_m, 0) AS autonomy_distance_m,
        COALESCE(c.crossing_count, 0) AS crossing_count,
        SAFE_DIVIDE(a.autonomy_distance_m, NULLIF(c.crossing_count, 0)) AS distance_per_crossing_m
    FROM autonomy_dist a
    FULL OUTER JOIN crossing_counts c ON a.robot_id = c.robot_id
    WHERE COALESCE(a.robot_id, c.robot_id) IS NOT NULL
    ORDER BY robot_id
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robot_ids),
            bigquery.ScalarQueryParameter("start_ts", "STRING", start_datetime),
            bigquery.ScalarQueryParameter("end_ts", "STRING", end_datetime),
            bigquery.ArrayQueryParameter("event_ids", "STRING", events),
        ]
    )

    df = bq.query(sql(query), job_config=job_config).result().to_dataframe()

    if df.empty and robot_ids:
        df = pd.DataFrame(
            {
                "robot_id": robot_ids,
                "autonomy_distance_m": 0,
                "crossing_count": 0,
                "distance_per_crossing_m": pd.NA,
            }
        )
    return df
