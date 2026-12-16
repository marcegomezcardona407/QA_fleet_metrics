"""Where the telemetry lives. Set these in .env or the shell; nothing here points at a real company.

GOOGLE_CLOUD_PROJECT   BigQuery project (default: the one your credentials use)
FLEET_BQ_DATASET       dataset that holds robot_state_events, bot_events, resources_monitor_v2, heartbeat_pulse
FLEET_ROBOT_COLUMN     column that holds the robot id in those tables (default: robot_id)
FLEET_ROBOT_ID_PREFIX  prefix some tables add before the robot id (default: none)
"""

from __future__ import annotations

import os

BQ_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT") or None
BQ_DATASET = os.environ.get("FLEET_BQ_DATASET", "telemetry")
ROBOT_COLUMN = os.environ.get("FLEET_ROBOT_COLUMN", "robot_id")
ROBOT_ID_PREFIX = os.environ.get("FLEET_ROBOT_ID_PREFIX", "")


def dataset_path() -> str:
    return f"{BQ_PROJECT}.{BQ_DATASET}" if BQ_PROJECT else BQ_DATASET


def sql(query: str) -> str:
    """Fill the dataset and robot-id column into a query written with __DATASET__ and __ROBOT__."""
    return query.replace("__DATASET__", dataset_path()).replace("__ROBOT__", ROBOT_COLUMN)
