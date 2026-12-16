#!/usr/bin/env python3
"""Run all Autonomy Trial metrics (single command) and export as ONE PDF table."""

from __future__ import annotations

import argparse
import os
import sys
import warnings
from pathlib import Path
from datetime import datetime

warnings.filterwarnings("ignore", category=UserWarning, module="google.auth._default")
warnings.filterwarnings("ignore", category=UserWarning, module="google.cloud.bigquery.table")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from fleet_metrics.metrics.distance_per_crossing import (
    DEFAULT_EVENT_IDS as CROSSING_EVENT_IDS,
)
from fleet_metrics.metrics.distance_per_intervention import (
    DEFAULT_EVENT_IDS as INTERVENTION_EVENT_IDS,
)
from fleet_metrics.metrics.mtbf import MTBF_EVENT_IDS as FAILURE_EVENT_IDS


BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None

OUT_COLS = [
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

COL_LABELS: dict[str, str] = {
    "robot_id": "Robot",
    "autonomy_rate_pct": "Autonomy %",
    "autonomy_distance_m": "Auto dist (m)",
    "total_distance_m": "Total dist (m)",
    "autonomy_speed_m_s": "Auto speed (m/s)",
    "intervention_count": "Interv #",
    "distance_per_intervention_m": "Dist/int (m)",
    "crossing_count": "Cross #",
    "distance_per_crossing_m": "Dist/cross (m)",
    "cpu_while_moving_avg_pct": "CPU auto %",
    "cpu_while_moving_samples": "CPU samples",
    "total_duration_hours": "Total dur (h)",
    "failure_count": "Failures #",
    "mtbf_autonomy_hours": "MTBF auto (h)",
    "mtbf_hours": "MTBF (h)",
}

NODE_OUT_COLS = ["node_name", "node_died_count"]
NODE_COL_LABELS: dict[str, str] = {
    "node_name": "Node name",
    "node_died_count": "Times died",
}


def _to_list(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def _norm_robot_ids(ids: list[str]) -> list[str]:
    return [x.strip().upper() for x in ids if x.strip()]


def _fmt(col: str, v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if col in {"intervention_count", "crossing_count", "cpu_while_moving_samples", "failure_count"}:
        try:
            return str(int(v))
        except Exception:
            return str(v)
    if col in {"autonomy_rate_pct", "cpu_while_moving_avg_pct"}:
        try:
            return f"{float(v):.2f}"
        except Exception:
            return str(v)
    if col in {"autonomy_speed_m_s"}:
        try:
            return f"{float(v):.4f}"
        except Exception:
            return str(v)
    if col in {"mtbf_autonomy_hours", "mtbf_hours", "total_distance_m", "autonomy_distance_m", "distance_per_intervention_m", "distance_per_crossing_m", "total_duration_hours"}:
        try:
            return f"{float(v):.2f}"
        except Exception:
            return str(v)
    return str(v)


def _write_table_pdf(
    df: pd.DataFrame,
    df_nodes: pd.DataFrame,
    df_fail_counts: pd.DataFrame,
    generated_at: str,
    out_pdf: Path,
    robots: list[str],
    start: str,
    end: str,
    title: str = "Autonomy Trial Metrics (table)",
    nodes_title: str = "Top dead nodes (RSRC06) - {robot}",
    fail_title: str = "Failure events breakdown (RSRC01/02/06/07)",
    fail_cols: list[str] | None = None,
    fail_labels: dict[str, str] | None = None,
) -> None:
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=10)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Robots: {', '.join(robots)}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 6, f"Range: {start}  ->  {end}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 6, f"Generated at: {generated_at}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    pdf.set_font("Helvetica", "B", 8)

    # Rough column widths (sum must fit page width). Values can wrap/truncate.
    # Landscape A4 width ~297mm; with margins we get ~277mm usable.
    col_widths = {
        "robot_id": 22,
        "autonomy_rate_pct": 22,
        "autonomy_distance_m": 26,
        "total_distance_m": 26,
        "autonomy_speed_m_s": 26,
        "intervention_count": 20,
        "distance_per_intervention_m": 30,
        "crossing_count": 16,
        "distance_per_crossing_m": 26,
        "cpu_while_moving_avg_pct": 22,
        "cpu_while_moving_samples": 26,
        "total_duration_hours": 22,
        "failure_count": 18,
        "mtbf_autonomy_hours": 20,
        "mtbf_hours": 18,
    }
    total_w = sum(col_widths[c] for c in OUT_COLS if c in col_widths)
    # If future columns change, normalize widths to fit.
    if total_w > 0:
        scale = 277.0 / total_w
    else:
        scale = 1.0

    # Header
    header_h = 10
    pdf.set_font("Helvetica", "B", 7)

    def _truncate_to_width(text: str, w: float) -> str:
        # Garantiza que el texto no se salga del recuadro (evita que se sobreescriba).
        if pdf.get_string_width(text) <= w - 1:
            return text
        ell = "..."
        base = text
        # recorta de a poco hasta que quepa
        while base and pdf.get_string_width(base + ell) > w - 1:
            base = base[:-1]
        if not base:
            return ell
        return base + ell

    for c in OUT_COLS:
        w = col_widths.get(c, 18) * scale
        label = COL_LABELS.get(c, c.replace("_", " "))
        label = _truncate_to_width(label, w)
        pdf.cell(w, header_h, label, border=1)
    pdf.ln(header_h)

    pdf.set_font("Helvetica", "", 8)
    row_h = 7
    for _, row in df.iterrows():
        for c in OUT_COLS:
            w = col_widths.get(c, 18) * scale
            txt = _fmt(c, row.get(c))
            pdf.cell(w, row_h, txt, border=1)
        pdf.ln(row_h)

    # Second section: top dead nodes (RSRC06), one table per robot.
    for robot in robots:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 8, nodes_title.format(robot=robot), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Range: {start}  ->  {end}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(2)

        node_col_widths = {"node_name": 210, "node_died_count": 67}
        node_total_w = sum(node_col_widths[c] for c in NODE_OUT_COLS)
        node_scale = 277.0 / node_total_w if node_total_w > 0 else 1.0

        pdf.set_font("Helvetica", "B", 9)
        for c in NODE_OUT_COLS:
            w = node_col_widths[c] * node_scale
            label = _truncate_to_width(NODE_COL_LABELS[c], w)
            pdf.cell(w, 9, label, border=1)
        pdf.ln(9)

        robot_nodes = df_nodes[df_nodes["robot_id"] == robot] if not df_nodes.empty else pd.DataFrame()
        pdf.set_font("Helvetica", "", 9)
        if robot_nodes.empty:
            pdf.cell(0, 8, "No node-died events found in the selected range.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        else:
            for _, row in robot_nodes.iterrows():
                for c in NODE_OUT_COLS:
                    w = node_col_widths[c] * node_scale
                    txt = str(row.get(c, ""))
                    txt = _truncate_to_width(txt, w)
                    pdf.cell(w, 8, txt, border=1)
                pdf.ln(8)

    # Third table: failures breakdown per robot (RSRC01/02/06/07).
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, fail_title, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")
    pdf.set_font("Helvetica", "", 10)
    pdf.ln(1)

    FAIL_OUT_COLS = fail_cols or ["robot_id", "killed_ram", "killed_cpu_max", "node_died", "killed_cpu_min", "failure_count"]
    FAIL_COL_LABELS: dict[str, str] = fail_labels or {
        "robot_id": "Robot",
        "killed_ram": "RSRC01",
        "killed_cpu_max": "RSRC02",
        "node_died": "RSRC06",
        "killed_cpu_min": "RSRC07",
        "failure_count": "Failures #",
    }
    fail_col_widths = {c: (30 if c == "robot_id" else 22) for c in FAIL_OUT_COLS}
    fail_total_w = sum(fail_col_widths[c] for c in FAIL_OUT_COLS)
    fail_scale = 277.0 / fail_total_w if fail_total_w > 0 else 1.0

    pdf.set_font("Helvetica", "B", 9)
    for c in FAIL_OUT_COLS:
        w = fail_col_widths[c] * fail_scale
        label = _truncate_to_width(FAIL_COL_LABELS[c], w)
        pdf.cell(w, 9, label, border=1)
    pdf.ln(9)

    pdf.set_font("Helvetica", "", 9)
    for _, row in df_fail_counts.iterrows():
        for c in FAIL_OUT_COLS:
            w = fail_col_widths[c] * fail_scale
            txt = _truncate_to_width(str(row.get(c, "")), w)
            pdf.cell(w, 8, txt, border=1)
        pdf.ln(8)

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_pdf))


def main() -> None:
    p = argparse.ArgumentParser(description="Run all DC metrics and export ONE PDF table.")
    p.add_argument("--robots", required=True, help="Comma-separated robot IDs (e.g. R103)")
    p.add_argument("--start", required=True, help="Start datetime (America/Bogota)")
    p.add_argument("--end", required=True, help="End datetime (America/Bogota)")
    p.add_argument("--min-speed", type=float, default=0.5, help="Min linear speed (m/s) for CPU while moving")
    p.add_argument("-o", "--output", default=None, help="Output PDF path (default: out/dc_all_metrics.pdf)")
    args = p.parse_args()

    robots = _norm_robot_ids(_to_list(args.robots))
    if not robots:
        print("No robot IDs.", file=sys.stderr)
        sys.exit(1)

    out_pdf = Path(args.output) if args.output else Path("out/dc_all_metrics.pdf")
    out_pdf = out_pdf.expanduser()
    # Evita que queden PDFs viejos si se reutiliza el mismo nombre/ruta.
    if out_pdf.exists():
        out_pdf.unlink()

    generated_at = datetime.now().isoformat(timespec="seconds")

    from google.cloud import bigquery

    from fleet_metrics.config import sql

    bq = bigquery.Client(project=BQ_PROJECT)
    start_ts_param = bigquery.ScalarQueryParameter("start_ts", "STRING", args.start)
    end_ts_param = bigquery.ScalarQueryParameter("end_ts", "STRING", args.end)

    # Query 1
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
    job_config1 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robots),
            start_ts_param,
            end_ts_param,
        ]
    )
    df1 = bq.query(sql(query1), job_config=job_config1).result().to_dataframe(create_bqstorage_client=False)

    # Query 2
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
    job_config2 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robots),
            start_ts_param,
            end_ts_param,
            bigquery.ArrayQueryParameter("intervention_event_ids", "STRING", INTERVENTION_EVENT_IDS),
            bigquery.ArrayQueryParameter("crossing_event_ids", "STRING", CROSSING_EVENT_IDS),
        ]
    )
    df2 = bq.query(sql(query2), job_config=job_config2).result().to_dataframe(create_bqstorage_client=False)

    # Query 3: CPU while Autonomy_Navigating (sin depender de speed/heartbeat)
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
    job_config3 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robots),
            start_ts_param,
            end_ts_param,
            bigquery.ScalarQueryParameter("min_speed", "FLOAT64", float(args.min_speed)),
        ]
    )
    df3 = bq.query(sql(query3), job_config=job_config3).result().to_dataframe(create_bqstorage_client=False)

    # Query 4: top dead nodes (RSRC06) in range, independent of autonomy/teleop.
    query4 = """
    WITH node_died_events AS (
      SELECT
        TRIM(UPPER(__ROBOT__)) AS robot_id,
        TO_JSON_STRING(record.event_info.`data`) AS data_json
      FROM `__DATASET__.bot_events`
      WHERE
        record.event_info.`data`.event_id = 'RSRC06'
        AND TRIM(UPPER(__ROBOT__)) IN UNNEST(@robot_ids)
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
        ) AS node_name
      FROM node_died_events
    )
    SELECT
      robot_id,
      node_name,
      COUNT(*) AS node_died_count
    FROM normalized
    GROUP BY robot_id, node_name
    ORDER BY robot_id, node_died_count DESC, node_name
    """
    job_config4 = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("robot_ids", "STRING", robots),
            start_ts_param,
            end_ts_param,
        ]
    )
    df_nodes = bq.query(sql(query4), job_config=job_config4).result().to_dataframe(create_bqstorage_client=False)
    for c in NODE_OUT_COLS:
        if c not in df_nodes.columns:
            df_nodes[c] = pd.NA
    if "node_died_count" in df_nodes.columns:
        df_nodes["node_died_count"] = df_nodes["node_died_count"].fillna(0).astype(int)
    if "node_died_count" in df_nodes.columns:
        df_nodes["node_died_count"] = df_nodes["node_died_count"].fillna(0).astype(int)
    keep_cols = ["robot_id"] + NODE_OUT_COLS
    for c in keep_cols:
        if c not in df_nodes.columns:
            df_nodes[c] = pd.NA
    df_nodes = df_nodes[keep_cols]

    # Merge
    df = pd.DataFrame({"robot_id": robots})
    if not df1.empty:
        df = df.merge(df1, on="robot_id", how="left")
    if not df2.empty:
        df = df.merge(df2, on="robot_id", how="left")
    if not df3.empty:
        df = df.merge(df3[["robot_id", "cpu_while_moving_avg_pct", "cpu_while_moving_samples"]], on="robot_id", how="left")

    # Fill for counts
    for c in [
        "intervention_count",
        "crossing_count",
        "killed_ram",
        "killed_cpu_max",
        "node_died",
        "killed_cpu_min",
        "cpu_while_moving_samples",
    ]:
        if c not in df.columns:
            df[c] = 0
        else:
            df[c] = df[c].fillna(0).astype(int)

    # Derived distance metrics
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

    # MTBF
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

    df_fail_counts = df[
        ["robot_id", "killed_ram", "killed_cpu_max", "node_died", "killed_cpu_min", "failure_count"]
    ].copy()

    # Ensure output columns exist
    for c in OUT_COLS:
        if c not in df.columns:
            df[c] = pd.NA
    df = df[OUT_COLS].sort_values("robot_id")

    _write_table_pdf(
        df,
        df_nodes=df_nodes,
        df_fail_counts=df_fail_counts,
        generated_at=generated_at,
        out_pdf=out_pdf,
        robots=robots,
        start=args.start,
        end=args.end,
    )
    print(f"Wrote PDF: {out_pdf}")


if __name__ == "__main__":
    main()

