"""Before a live pipeline run spends anything: say how many calls, about how much, and wait for yes.

The comparison (ai_reader.compare_models) already does this. The live pipeline has two paid steps,
the AI notes reader and the Phase 4 adviser, so it does the same, once, before the first call.
Off and saved modes never reach this module.

The estimate is an upper bound: every note the phrase reader could not read and that has no saved
answer, and every company at each drafted review date, in every database the run builds.
"""

from __future__ import annotations

import os
from pathlib import Path

from calder_abm.ai_reader import (
    AIReaderError,
    _answers_path,
    _model_settings,
    _unmatched_notes,
    body_sha256,
    build_instructions,
    estimate_cost,
    load_saved,
)
from calder_abm.util import loads

STOPPED = "Stopped before any call. Nothing was spent. The AI steps ran as saved mode, with no model called."


def _reader_row(conn, cfg: dict, builds: int) -> dict:
    settings = cfg["ai_reader"]
    model_id = (settings.get("reader_model") or "").strip()
    if not model_id:
        raise AIReaderError("No model has been chosen yet. Set reader_model after the comparison. Nothing was written.")
    saved = load_saved(_answers_path(cfg, None), model_id, settings["prompt_version"])
    bodies = []
    for note in _unmatched_notes(conn):
        body = loads(note["attributes_json"]).get("note_body") or ""
        if body_sha256(body) not in saved:
            bodies.append(body)
    calls = min(len(bodies), int(settings["max_calls_per_run"])) * builds
    avg_body = sum(len(b) for b in bodies) / max(1, len(bodies))
    prompt_tokens = int((len(build_instructions(cfg)) + avg_body) / 4) + 300
    usage = {"input": prompt_tokens * calls, "output": 150 * calls}
    return {
        "step": "AI notes reader",
        "model": model_id,
        "count": len(bodies),
        "unit": "notes with no saved answer",
        "calls": calls,
        "cost": estimate_cost(usage, _model_settings(cfg, model_id)["price_per_million"]),
    }


def _adviser_row(conn, cfg: dict, builds: int) -> dict:
    from calder_abm.ai_adviser import _model_id

    settings = cfg["ai_adviser"]
    model_id = _model_id(cfg)
    if not model_id:
        raise AIReaderError("No model has been chosen yet. Set reader_model or adviser_model. Nothing was written.")
    companies = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    which = (settings.get("review_dates") or "latest").strip().lower()
    from calder_abm.db import build_reviews

    dates = 1 if which == "latest" else len(build_reviews(conn, cfg))
    calls = min(companies * dates, int(settings["max_calls_per_run"])) * builds
    # Each packet: the instructions, up to max_records_sent one-line records, the action and the questions.
    prompt_tokens = int((len(settings["instructions"]) + int(settings["max_records_sent"]) * 120 + 600) / 4) + 300
    usage = {"input": prompt_tokens * calls, "output": int(settings["max_output_tokens"]) * calls}
    return {
        "step": "AI adviser",
        "model": model_id,
        "count": companies,
        "unit": "companies" + ("" if dates == 1 else f" at {dates} review dates"),
        "calls": calls,
        "cost": estimate_cost(usage, _model_settings(cfg, model_id)["price_per_million"]),
    }


def estimate(conn, cfg: dict, builds: int = 1) -> list[dict]:
    """One row per paid step. builds = how many databases this run builds (the messy book, plus the clean twin)."""
    return [_reader_row(conn, cfg, builds), _adviser_row(conn, cfg, builds)]


def render(rows: list[dict], builds: int) -> str:
    lines = []
    for row in rows:
        lines.append(f"{row['step']} ({row['model']}): {row['count']} {row['unit']}, {row['calls']} calls, about ${row['cost']:.2f} at most.")
    total = sum(row["cost"] for row in rows)
    copies = "" if builds == 1 else f" The clean copy is built too, so the counts cover {builds} databases; a note already answered is not sent again."
    lines.append(f"Estimated total: about ${total:.2f} at most. Your provider spending limits still apply.{copies}")
    return "\n".join(lines)


def confirm(conn, cfg: dict, builds: int = 1, skip: bool = False, ask=input) -> bool:
    """Print the estimate. Return True to go on. skip (the --yes flag) prints the estimate and does not ask."""
    rows = estimate(conn, cfg, builds)
    print(render(rows, builds))
    if skip:
        return True
    return ask("Type yes to start: ").strip().lower() == "yes"


def stop() -> None:
    """Carry on without a model: the rest of this process runs as saved mode."""
    print(STOPPED)
    os.environ["CALDER_AI"] = "saved"
