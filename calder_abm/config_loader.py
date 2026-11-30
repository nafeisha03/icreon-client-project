"""Load the YAML rules once per process."""

from __future__ import annotations

from functools import lru_cache

import yaml

from calder_abm.paths import CONFIG


@lru_cache(maxsize=1)
def load_all() -> dict:
    names = [
        "scenario",
        "stages",
        "stage_rules",
        "signal_model",
        "action_playbook",
        "budget_rules",
        "source_mappings",
        "notes_phrases",
        "failure_modes",
        "icp",
        "priority_rules",
        "marketing_measures",
        "ai_reader",
        "ai_adviser",
        "trace",
        "roles",
        "tone",
        "write_back",
        "ask",
        "today",
        "headings",
    ]
    cfg = {}
    for name in names:
        cfg[name] = yaml.safe_load((CONFIG / f"{name}.yaml").read_text())
    cfg["stage_by_id"] = {row["id"]: row for row in cfg["stages"]["stages"]}
    cfg["signal_by_id"] = cfg["signal_model"]["signals"]
    return cfg


def funnel_rank(cfg: dict, stage: str | None) -> int:
    if not stage:
        return -1
    row = cfg["stage_by_id"].get(stage)
    if not row:
        return -1
    return int(row["funnel_rank"])


def display_stage(cfg: dict, stage: str | None) -> str:
    if not stage:
        return ""
    row = cfg["stage_by_id"].get(stage)
    if not row:
        return stage
    return row["display"]
