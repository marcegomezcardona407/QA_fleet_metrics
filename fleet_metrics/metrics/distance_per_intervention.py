"""Distance per intervention: autonomy distance / count of intervention events."""

from __future__ import annotations

import os

from google.cloud import bigquery
from fleet_metrics.config import sql
import pandas as pd

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None

DEFAULT_EVENT_IDS = [
    "NAVI01", "NAVI02", "NAVI03", "NAVI04", "NAVI05", "NAVI06", "NAVI07", "NAVI08", "NAVI09",
    "NAVI10", "NAVI11", "NAVI12", "NAVI13", "NAVI14", "NAVI15",
]


def get_distance_per_intervention(
    robot_ids: list[str],
    start_datetime: str,
    end_datetime: str,
    *,
    event_ids: list[str] | None = None,
    client: bigquery.Client | None = None,
) -> pd.DataFrame:
    """Distance (Autonomy_Navigating) per intervention count (bot_events) per robot.

    Metric: autonomy_distance_m / intervention_count. Distances in meters (from
    record.state_info.data.distance_traveled). intervention_count = number of
    events with event_id in event_ids (e.g. NAVI01, NAVI02, ...).

    Args:
        robot_ids: List of robot IDs (__ROBOT__).
        start_datetime: Start datetime (America/Bogota).
        end_datetime: End datetime (America/Bogota).
        event_ids: Event IDs to count as interventions. Default: NAVI01, NAVI02,
            NAVI03, NAVI04, NAVI05, NAVI06–NAVI15.
        client: Optional BigQuery client.

    Returns:
        DataFrame: robot_id, autonomy_distance_m, intervention_count,
        distance_per_intervention_m (null when intervention_count = 0).
    """
    if not robot_ids:
        return pd.DataFrame(
            columns=[
                "robot_id",
                "autonomy_distance_m",
                "intervention_count",
                "distance_per_intervention_m",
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
    intervention_counts AS (
        SELECT
            __ROBOT__ AS robot_id,
            COUNT(*) AS intervention_count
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
        COALESCE(a.robot_id, i.robot_id) AS robot_id,
        COALESCE(a.autonomy_distance_m, 0) AS autonomy_distance_m,
        COALESCE(i.intervention_count, 0) AS intervention_count,
        SAFE_DIVIDE(a.autonomy_distance_m, NULLIF(i.intervention_count, 0)) AS distance_per_intervention_m
    FROM autonomy_dist a
    FULL OUTER JOIN intervention_counts i ON a.robot_id = i.robot_id
    WHERE COALESCE(a.robot_id, i.robot_id) IS NOT NULL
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

    # Si BQ no devolvió filas, rellenar una por robot con 0 (para que no salga vacío)
    if df.empty and robot_ids:
        df = pd.DataFrame(
            {
                "robot_id": robot_ids,
                "autonomy_distance_m": 0,
                "intervention_count": 0,
                "distance_per_intervention_m": pd.NA,
            }
        )
    return df
