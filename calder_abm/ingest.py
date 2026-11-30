"""Read the export files exactly as they arrived."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many


def run(conn, raw_dir: Path) -> int:
    cfg = load_all()
    files = list(cfg["source_mappings"]["files"])
    rows = []
    raw_id = 1
    for name in files:
        path = raw_dir / name
        if not path.exists():
            continue
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        for offset, record in enumerate(frame.to_dict(orient="records"), start=2):
            rows.append(
                {
                    "raw_id": raw_id,
                    "source_file": name,
                    "source_row": offset,
                    "payload_json": json.dumps(record, ensure_ascii=False),
                }
            )
            raw_id += 1
    insert_many(conn, "raw_records", rows)
    return len(rows)
