"""MTBF: Mean Time Between Failures = total_operating_time / count(RSRC01, RSRC02, RSRC06, RSRC07)."""

from __future__ import annotations

import os

from google.cloud import bigquery
from fleet_metrics.config import sql
import pandas as pd

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None

# Eventos de falla de recursos (como en el informe de tu amigo)
MTBF_EVENT_IDS = ("RSRC01", "RSRC02", "RSRC06", "RSRC07")  # RAM, CPU_MAX, Node_died, CPU_MIN


def get_mtbf(
    robot_ids: list[str],
    start_datetime: str,
    end_datetime: str,
    *,
    event_ids: tuple[str, ...] | None = None,
    client: bigquery.Client | None = None,
) -> pd.DataFrame:
    """MTBF por robot: tiempo total de operación / número de eventos RSRC01, RSRC02, RSRC06, RSRC07.

    Tiempo total = suma de duration en robot_state_events en el rango.
    Fallas = conteo de bot_events con event_id en (RSRC01, RSRC02, RSRC06, RSRC07).

    Args:
        robot_ids: Lista de robot IDs (__ROBOT__).
        start_datetime: Inicio del rango (ej. "2026-03-08 08:00:00").
        end_datetime: Fin del rango.
        event_ids: Event IDs a contar como falla. Default: RSRC01, RSRC02, RSRC06, RSRC07.
        client: Cliente BigQuery opcional.

    Returns:
        DataFrame: robot_id, total_duration_hours, failure_count, mtbf_hours
        (+ opcional: killed_ram, killed_cpu_max, node_died, killed_cpu_min).
    """
    if not robot_ids:
        return pd.DataFrame(
            columns=[
                "robot_id",
                "total_duration_hours",
                "failure_count",
                "mtbf_hours",
                "killed_ram",
                "killed_cpu_max",
                "node_died",
                "killed_cpu_min",
            ]
        )

    start_datetime = start_datetime.strip().rstrip("~")
    end_datetime = end_datetime.strip().rstrip("~")

    events = event_ids if event_ids is not None else MTBF_EVENT_IDS
    bq = client or bigquery.Client(project=BQ_PROJECT)

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("'", "''")

    start_sql = esc(start_datetime)
    end_sql = esc(end_datetime)
    robots_in = "(" + ", ".join("'" + esc(r) + "'" for r in robot_ids) + ")"
    events_in = "(" + ", ".join("'" + esc(e) + "'" for e in events) + ")"

    # Tiempo total por robot (suma de duration en el rango)
    # Usamos timestamp en segundos para filtrar como en el resto del repo
    query = f"""
    WITH time_total AS (
        SELECT
            __ROBOT__ AS robot_id,
            SUM(record.state_info.data.duration) AS total_duration_sec
        FROM `__DATASET__.robot_state_events`
        WHERE __ROBOT__ IN {robots_in}
          AND TIMESTAMP_SECONDS(CAST(record.state_info.timestamp AS INT64))
              BETWEEN TIMESTAMP('{start_sql}') AND TIMESTAMP('{end_sql}')
        GROUP BY __ROBOT__
    ),
    failure_counts AS (
        SELECT
            __ROBOT__ AS robot_id,
            SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC01' THEN 1 ELSE 0 END) AS killed_ram,
            SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC02' THEN 1 ELSE 0 END) AS killed_cpu_max,
            SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC06' THEN 1 ELSE 0 END) AS node_died,
            SUM(CASE WHEN record.event_info.`data`.event_id = 'RSRC07' THEN 1 ELSE 0 END) AS killed_cpu_min
        FROM `__DATASET__.bot_events`
        WHERE __ROBOT__ IN {robots_in}
          AND record.event_info.`data`.event_id IN {events_in}
          AND TIMESTAMP_SECONDS(CAST(timestamp AS INT64))
              BETWEEN TIMESTAMP('{start_sql}') AND TIMESTAMP('{end_sql}')
        GROUP BY __ROBOT__
    )
    SELECT
        t.robot_id,
        t.total_duration_sec / 3600.0 AS total_duration_hours,
        COALESCE(f.killed_ram, 0) + COALESCE(f.killed_cpu_max, 0)
            + COALESCE(f.node_died, 0) + COALESCE(f.killed_cpu_min, 0) AS failure_count,
        SAFE_DIVIDE(t.total_duration_sec / 3600.0,
            NULLIF(COALESCE(f.killed_ram, 0) + COALESCE(f.killed_cpu_max, 0)
                + COALESCE(f.node_died, 0) + COALESCE(f.killed_cpu_min, 0), 0)) AS mtbf_hours,
        COALESCE(f.killed_ram, 0) AS killed_ram,
        COALESCE(f.killed_cpu_max, 0) AS killed_cpu_max,
        COALESCE(f.node_died, 0) AS node_died,
        COALESCE(f.killed_cpu_min, 0) AS killed_cpu_min
    FROM time_total t
    LEFT JOIN failure_counts f ON t.robot_id = f.robot_id
    ORDER BY t.robot_id
    """

    job_config = bigquery.QueryJobConfig()
    df = bq.query(sql(query), job_config=job_config).result().to_dataframe()

    # Si un robot no tuvo eventos, failure_count puede venir null; rellenar 0
    if not df.empty and "failure_count" in df.columns:
        df["failure_count"] = df["failure_count"].fillna(0).astype(int)
    return df
