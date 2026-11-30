"""Project paths. Tests point CALDER_DATA_DIR at a temporary folder."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
CONFIG = PROJECT / "config"
SCHEMA = PROJECT / "sql" / "schema.sql"


def data_root() -> Path:
    override = os.environ.get("CALDER_DATA_DIR")
    if override:
        return Path(override)
    return PROJECT / "data"


def partner_html_path() -> Path:
    override = os.environ.get("CALDER_PARTNER_OUT")
    if override:
        return Path(override)
    return PROJECT / "Calder-Hollis-Partner-View.html"


def failure_doc_path() -> Path:
    if os.environ.get("CALDER_DATA_DIR"):
        return data_root() / "failure-modes.md"
    return PROJECT / "docs" / "failure-modes.md"
