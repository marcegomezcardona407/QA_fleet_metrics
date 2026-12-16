#!/usr/bin/env python3
"""Diagnóstico del join resources_monitor_v2 + heartbeat_pulse para CPU while moving."""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=UserWarning, module="google.auth._default")
warnings.filterwarnings("ignore", category=UserWarning, module="google.cloud.bigquery.table")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google.cloud import bigquery
from fleet_metrics.config import sql, ROBOT_ID_PREFIX
import os

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None


def run(q: str, params: list | None = None) -> list[dict]:
    client = bigquery.Client(project=BQ_PROJECT)
    config = bigquery.QueryJobConfig(query_parameters=params) if params else None
    return list(client.query(sql(q), job_config=config).result())


def main() -> None:
    robot = "R101"  # cambiar si pruebas otro
    start_ts = "2026-03-05 10:00:00"
    end_ts = "2026-03-05 13:00:00"

    if len(sys.argv) >= 4:
        robot = sys.argv[1].strip()
        start_ts = sys.argv[2].strip()
        end_ts = sys.argv[3].strip()

    params = [
        bigquery.ArrayQueryParameter("robot_ids", "STRING", [robot]),
        bigquery.ScalarQueryParameter("start_ts", "STRING", start_ts),
        bigquery.ScalarQueryParameter("end_ts", "STRING", end_ts),
    ]

    print("--- 1) Filas en resources_monitor_v2 (autonomousNav2, state_pct=100) ---")
    q1 = """
    SELECT COUNT(*) AS n
    FROM `__DATASET__.resources_monitor_v2`
    WHERE __ROBOT__ IN UNNEST(@robot_ids)
      AND record.results_rsrc_monitor.`data`.general_stats.fsm_state[OFFSET(0)] = "autonomousNav2"
      AND record.results_rsrc_monitor.`data`.general_stats.state_pct[OFFSET(0)] = 100.0
      AND TIMESTAMP_SECONDS(CAST(timestamp AS INT64))
          BETWEEN TIMESTAMP(@start_ts, "America/Bogota") AND TIMESTAMP(@end_ts, "America/Bogota")
    """
    r1 = run(q1, params)
    print(r1[0]["n"], "filas")
    if r1[0]["n"] == 0:
        print("  -> Sin filas aquí: revisa robot_id, fechas o que la tabla tenga datos para ese rango.\n")

    print("--- 2) Formato robot_id en heartbeat_pulse (muestra 5) ---")
    q2_any = """
    SELECT robot_id, send_time, server_time, bot_linear_speed
    FROM `__DATASET__.heartbeat_pulse`
    WHERE send_time >= @start_ts AND send_time <= @end_ts
    LIMIT 5
    """
    try:
        r2 = run(q2_any, params)
        if not r2:
            print("  Ninguna fila en heartbeat_pulse en ese rango (revisa send_time / fechas).")
        else:
            for row in r2:
                print("  ", dict(row))
            print("  (Comprueba el formato del robot_id y FLEET_ROBOT_ID_PREFIX.)")
    except Exception as e:
        print("  Error (puede ser nombre de columna o tipo):", e)

    print("\n--- 3) Conteo heartbeat_pulse con robot_id = prefijo + robot ---")
    robot_id_concat = f"{ROBOT_ID_PREFIX}{robot}"
    params3 = params + [bigquery.ScalarQueryParameter("robot_id_concat", "STRING", robot_id_concat)]
    q3 = """
    SELECT robot_id, COUNT(*) AS n
    FROM `__DATASET__.heartbeat_pulse`
    WHERE send_time >= @start_ts AND send_time <= @end_ts
      AND robot_id = @robot_id_concat
    GROUP BY robot_id
    """
    try:
        r3 = run(q3, params3)
        if r3:
            print("  ", r3[0]["robot_id"], "->", r3[0]["n"], "filas")
        else:
            print("  0 filas con robot_id = '" + robot_id_concat + "'")
    except Exception as e:
        print("  Error:", e)

    print("\n--- 4) Join sin filtro speed (solo existencia de join) ---")
    q4 = """
    WITH resource_monitor AS (
        SELECT __ROBOT__, timestamp,
               record.results_rsrc_monitor.`data`.general_stats.cpu_usage AS cpu_usage
        FROM `__DATASET__.resources_monitor_v2`
        WHERE __ROBOT__ IN UNNEST(@robot_ids)
          AND record.results_rsrc_monitor.`data`.general_stats.fsm_state[OFFSET(0)] = "autonomousNav2"
          AND record.results_rsrc_monitor.`data`.general_stats.state_pct[OFFSET(0)] = 100.0
          AND TIMESTAMP_SECONDS(CAST(timestamp AS INT64))
              BETWEEN TIMESTAMP(@start_ts, "America/Bogota") AND TIMESTAMP(@end_ts, "America/Bogota")
    )
    SELECT rm.__ROBOT__, rm.timestamp, rm.cpu_usage,
           AVG(hp.bot_linear_speed) AS avg_speed
    FROM resource_monitor rm
    JOIN `__DATASET__.heartbeat_pulse` hp
      ON CONCAT('__ROBOT__', rm.__ROBOT__) = hp.robot_id
      AND hp.send_time >= @start_ts AND hp.send_time <= @end_ts
      AND (CAST(hp.server_time AS INT64) * 0.001) BETWEEN rm.timestamp - 180 AND rm.timestamp
    GROUP BY rm.__ROBOT__, rm.timestamp, rm.cpu_usage
    LIMIT 3
    """
    try:
        r4 = run(q4, params)
        print("  Filas después del join (muestra 3):", len(r4))
        for row in r4:
            print("  ", dict(row))
        if len(r4) == 0:
            print("  -> El join no devuelve filas: revisa robot_id (CONCAT vs formato real) o ventana send_time / server_time.")
    except Exception as e:
        print("  Error:", e)

    print("\n--- 5) Tipo de send_time (ejemplo) ---")
    q5 = """
    SELECT send_time, TYPEOF(send_time) AS tipo_send_time, server_time, TYPEOF(server_time) AS tipo_server_time
    FROM `__DATASET__.heartbeat_pulse`
    WHERE send_time >= @start_ts AND send_time <= @end_ts
    LIMIT 1
    """
    try:
        r5 = run(q5, params)
        if r5:
            print("  ", dict(r5[0]))
    except Exception as e:
        print("  Error:", e)


if __name__ == "__main__":
    main()
