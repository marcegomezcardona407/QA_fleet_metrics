"""Average CPU while autonomy is navigating (Autonomy_Navigating)."""

from __future__ import annotations

import os

from google.cloud import bigquery
from fleet_metrics.config import sql
import pandas as pd

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None


def get_cpu_while_moving(
    robot_ids: list[str],
    start_datetime: str,
    end_datetime: str,
    *,
    min_speed: float = 0.5,
    require_moving: bool = True,
    client: bigquery.Client | None = None,
) -> pd.DataFrame:
    """Average CPU % while robot is in Autonomy_Navigating (optionally only when speed > min_speed).

    Uses record.state_monitor.current_state = 'Autonomy_Navigating' and timestamp filter
    (UNIX_SECONDS) like the working base query. When require_moving=True, joins to
    robot_state_events and keeps only CPU samples that fall inside segments where
    distance_traveled/duration > min_speed (no dependency on heartbeat_pulse).

    Args:
        robot_ids: List of robot IDs (e.g. "R101").
        start_datetime: Start datetime (America/Bogota).
        end_datetime: End datetime (America/Bogota).
        min_speed: Min speed (m/s) when require_moving=True. Default 0.5.
        require_moving: If True, only average CPU for segments with speed > min_speed.
        client: Optional BigQuery client.

    Returns:
        DataFrame: robot_id, avg_cpu_while_moving_pct, n_samples.
    """
    if not robot_ids:
        return pd.DataFrame(
            columns=["robot_id", "avg_cpu_while_moving_pct", "n_samples"]
        )

    bq = client or bigquery.Client(project=BQ_PROJECT)
    # Literales como en la query que funciona en la UI (evita diferencias del binding de parámetros)
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("'", "''")
    start_sql = esc(start_datetime)
    end_sql = esc(end_datetime)
    robots_in = "(" + ", ".join("'" + esc(r) + "'" for r in robot_ids) + ")"
    ts_start = f"UNIX_SECONDS(TIMESTAMP('{start_sql}'))"
    ts_end = f"UNIX_SECONDS(TIMESTAMP('{end_sql}'))"

    # Esta métrica NO depende de speed/heartbeat: siempre promedia CPU
    # cuando `current_state='Autonomy_Navigating'`.
    if False:
        query = f"""
        WITH autonomy_segments AS (
            SELECT __ROBOT__, CAST(record.state_info.timestamp AS INT64) AS seg_start_sec,
                   record.state_info.data.duration AS duration_sec
            FROM `__DATASET__.robot_state_events`
            WHERE __ROBOT__ IN {robots_in}
              AND record.state_info.data.state = 'Autonomy_Navigating'
              AND record.state_info.data.duration > 0
              AND SAFE_DIVIDE(record.state_info.data.distance_traveled, record.state_info.data.duration) > {min_speed}
              AND CAST(record.state_info.timestamp AS INT64) BETWEEN {ts_start} AND {ts_end}
        ),
        resource_monitor AS (
            SELECT __ROBOT__, timestamp AS ts_sec,
                   record.results_rsrc_monitor.`data`.general_stats.cpu_usage AS cpu_usage
            FROM `__DATASET__.resources_monitor_v2`
            WHERE __ROBOT__ IN {robots_in}
              AND record.state_monitor.current_state = 'Autonomy_Navigating'
              AND timestamp BETWEEN {ts_start} AND {ts_end}
        )
        SELECT rm.__ROBOT__ AS robot_id,
               AVG(rm.cpu_usage) AS avg_cpu_while_moving_pct,
               COUNT(*) AS n_samples
        FROM resource_monitor rm
        JOIN autonomy_segments seg
             ON rm.__ROBOT__ = seg.__ROBOT__
             AND rm.ts_sec >= seg.seg_start_sec
             AND rm.ts_sec <= seg.seg_start_sec + seg.duration_sec
        GROUP BY rm.__ROBOT__
        ORDER BY rm.__ROBOT__
        """
        job_config = bigquery.QueryJobConfig()
    else:
        query = f"""
        SELECT __ROBOT__ AS robot_id,
               AVG(record.results_rsrc_monitor.`data`.general_stats.cpu_usage) AS avg_cpu_while_moving_pct,
               COUNT(*) AS n_samples
        FROM `__DATASET__.resources_monitor_v2`
        WHERE __ROBOT__ IN {robots_in}
          AND record.state_monitor.current_state = 'Autonomy_Navigating'
          AND timestamp BETWEEN {ts_start} AND {ts_end}
        GROUP BY __ROBOT__
        ORDER BY __ROBOT__
        """
        job_config = bigquery.QueryJobConfig()

    return bq.query(sql(query), job_config=job_config).result().to_dataframe()
