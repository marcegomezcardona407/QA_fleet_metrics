"""Compute Autonomy Trial metrics from CSV files instead of BigQuery.

Reads two tables with the same shape as the telemetry tables used by the BigQuery
scripts (one row per state segment, one row per robot event) and returns the same
DataFrames that ``scripts/run_all_metrics_to_pdf.py`` builds, so the PDF writer
can be reused unchanged.

Expected columns
----------------
robot_state_events.csv : robot_id, event_timestamp, state, duration_s, distance_m, cpu_pct
bot_events.csv         : robot_id, event_timestamp, event_id, data   (data = JSON text)

Both the fleet simulator's event ids (INT*, CRS*, FAIL*) and the production ids
(NAVI*, NAV236-NAV259, RSRC01/02/06/07) are recognised, so an export from BigQuery
in this shape works too.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from fleet_metrics.metrics.distance_per_crossing import (
    DEFAULT_EVENT_IDS as PROD_CROSSING_IDS,
)
from fleet_metrics.metrics.distance_per_intervention import (
    DEFAULT_EVENT_IDS as PROD_INTERVENTION_IDS,
)

AUTONOMY_STATE = "Autonomy_Navigating"

SIM_INTERVENTION_IDS = ["INT01", "INT02", "INT03", "INT04"]  # INT04: manual control from the simulator
SIM_CROSSING_IDS = ["CRS01"]

INTERVENTION_IDS = list(PROD_INTERVENTION_IDS) + SIM_INTERVENTION_IDS
CROSSING_IDS = list(PROD_CROSSING_IDS) + SIM_CROSSING_IDS

# event id -> failure column in the breakdown table
FAILURE_COLUMNS: dict[str, str] = {
    "RSRC01": "killed_ram",
    "RSRC02": "killed_cpu_max",
    "RSRC06": "node_died",
    "RSRC07": "killed_cpu_min",
    "FAIL02": "killed_ram",
    "FAIL01": "killed_cpu_max",
    "FAIL03": "node_died",
    "FAIL04": "network_lost",
}
FAIL_OUT_COLS = ["robot_id", "killed_ram", "killed_cpu_max", "node_died", "killed_cpu_min", "network_lost", "failure_count"]
FAIL_COL_LABELS = {
    "robot_id": "Robot",
    "killed_ram": "RAM",
    "killed_cpu_max": "CPU max",
    "node_died": "Node died",
    "killed_cpu_min": "CPU min",
    "network_lost": "Network lost",
    "failure_count": "Failures #",
}
NODE_DIED_IDS = {k for k, v in FAILURE_COLUMNS.items() if v == "node_died"}
NODE_KEYS = ("node_name", "node", "name", "dead_node", "node_died", "data")

STATE_COLS = ["robot_id", "event_timestamp", "state", "duration_s", "distance_m", "cpu_pct"]
EVENT_COLS = ["robot_id", "event_timestamp", "event_id", "data"]


def _read(path: Path, cols: list[str]) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"robot_id": str})
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"{path.name} is missing columns: {', '.join(missing)}")
    df["robot_id"] = df["robot_id"].astype(str).str.strip().str.upper()
    df["event_timestamp"] = pd.to_datetime(df["event_timestamp"])
    return df


def load_csvs(states_csv: Path, events_csv: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    states = _read(states_csv, STATE_COLS)
    for c in ("duration_s", "distance_m", "cpu_pct"):
        states[c] = pd.to_numeric(states[c], errors="coerce").fillna(0.0)
    events = _read(events_csv, EVENT_COLS)
    events["event_id"] = events["event_id"].astype(str).str.strip().str.upper()
    return states, events


def _filter(df: pd.DataFrame, robots: list[str] | None, start, end) -> pd.DataFrame:
    if robots:
        df = df[df["robot_id"].isin(robots)]
    if start is not None:
        df = df[df["event_timestamp"] >= pd.Timestamp(start)]
    if end is not None:
        df = df[df["event_timestamp"] <= pd.Timestamp(end)]
    return df


def _node_name(raw) -> str:
    try:
        data = json.loads(raw) if isinstance(raw, str) else {}
    except json.JSONDecodeError:
        data = {}
    if isinstance(data, dict):
        for k in NODE_KEYS:
            v = data.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return "UNKNOWN_NODE"


def compute_metrics(
    states: pd.DataFrame,
    events: pd.DataFrame,
    robots: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[str]]:
    """Return (metrics, top dead nodes, failure breakdown, robots), matching the BigQuery PDF script."""
    st = _filter(states, robots, start, end)
    ev = _filter(events, robots, start, end)
    robot_list = robots or sorted(set(st["robot_id"]) | set(ev["robot_id"]))
    df = pd.DataFrame({"robot_id": robot_list})

    auto = st["state"] == AUTONOMY_STATE
    g = st.assign(
        auto_dist=st["distance_m"].where(auto, 0.0),
        auto_time=st["duration_s"].where(auto, 0.0),
        cpu_weighted=(st["cpu_pct"] * st["duration_s"]).where(auto, 0.0),
        auto_rows=auto.astype(int),
    ).groupby("robot_id").agg(
        total_distance_m=("distance_m", "sum"),
        autonomy_distance_m=("auto_dist", "sum"),
        autonomy_time_s=("auto_time", "sum"),
        total_duration_s=("duration_s", "sum"),
        cpu_weighted=("cpu_weighted", "sum"),
        cpu_while_moving_samples=("auto_rows", "sum"),
    ).reset_index()
    df = df.merge(g, on="robot_id", how="left")
    for c in ("total_distance_m", "autonomy_distance_m", "autonomy_time_s", "total_duration_s", "cpu_weighted"):
        df[c] = df[c].fillna(0.0)

    def ratio(num, den, scale=1.0):
        return (num / den * scale).where(den > 0)

    df["autonomy_rate_pct"] = ratio(df["autonomy_distance_m"], df["total_distance_m"], 100.0)
    df["autonomy_speed_m_s"] = ratio(df["autonomy_distance_m"], df["autonomy_time_s"])
    df["cpu_while_moving_avg_pct"] = ratio(df["cpu_weighted"], df["autonomy_time_s"])
    df["total_duration_hours"] = df["total_duration_s"] / 3600.0

    counts = pd.DataFrame({
        "robot_id": ev["robot_id"],
        "intervention_count": ev["event_id"].isin(INTERVENTION_IDS).astype(int),
        "crossing_count": ev["event_id"].isin(CROSSING_IDS).astype(int),
    })
    for col in sorted(set(FAILURE_COLUMNS.values())):
        ids = [k for k, v in FAILURE_COLUMNS.items() if v == col]
        counts[col] = ev["event_id"].isin(ids).astype(int)
    counts = counts.groupby("robot_id").sum().reset_index()
    df = df.merge(counts, on="robot_id", how="left")
    count_cols = ["intervention_count", "crossing_count", *sorted(set(FAILURE_COLUMNS.values())), "cpu_while_moving_samples"]
    for c in count_cols:
        df[c] = df[c].fillna(0).astype(int)

    df["distance_per_intervention_m"] = ratio(df["autonomy_distance_m"], df["intervention_count"])
    df["distance_per_crossing_m"] = ratio(df["autonomy_distance_m"], df["crossing_count"])
    df["failure_count"] = df[sorted(set(FAILURE_COLUMNS.values()))].sum(axis=1).astype(int)
    df["mtbf_hours"] = ratio(df["total_duration_hours"], df["failure_count"])
    df["mtbf_autonomy_hours"] = ratio(df["autonomy_time_s"] / 3600.0, df["failure_count"])

    died = ev[ev["event_id"].isin(NODE_DIED_IDS)]
    if died.empty:
        df_nodes = pd.DataFrame(columns=["robot_id", "node_name", "node_died_count"])
    else:
        df_nodes = (
            died.assign(node_name=died["data"].map(_node_name))
            .groupby(["robot_id", "node_name"]).size().reset_index(name="node_died_count")
            .sort_values(["robot_id", "node_died_count", "node_name"], ascending=[True, False, True])
        )

    df_fail = df[FAIL_OUT_COLS].copy()
    return df.sort_values("robot_id").reset_index(drop=True), df_nodes, df_fail, robot_list


def time_window(states: pd.DataFrame, events: pd.DataFrame) -> tuple[str, str]:
    ts = pd.concat([states["event_timestamp"], events["event_timestamp"]])
    if ts.empty:
        return "", ""
    return ts.min().isoformat(sep=" "), ts.max().isoformat(sep=" ")
