"""Pipeline as plain data: every company the person may open on one review date, most attention points first, with
the eight columns the Streamlit page shows (app.py, _pipeline and _pipeline_cells). The search and the switches
narrow the lines here, as on the dashboard, so the browser counts nothing. The words and numbers are the rules';
the only thing worked out here is how long the bar under the attention points is drawn."""

from __future__ import annotations

from collections import Counter

from calder_abm.text import stage_label
from dashboard import access, ui
from dashboard.queries import account_tones, pipeline_rows, reviews
from dashboard.views.words import short_date

COLUMNS = ("Company", "Stage", "Attention points", "Trend", "Confidence", "Attention", "Tone", "Next step")
HELP = {
    "Tone": "How the words in recent client messages and notes read, from a written word list. A reading, not evidence: it never changes the stage, the attention points or the next step.",
    "Attention points": "Written rules added up, to say who to look at first. Not a probability.",
}
NO_OWNER = "No owner named"
EVERYONE = "Everyone"
NOT_YOURS = "No company on the list names you as its owner on this date."
NO_MATCH = "No company matches this search."


def cells(row: dict, tone: dict | None, low: int, high: int) -> dict:
    """One company's line, as the words and numbers the rules wrote, and how its marks are drawn."""
    points = row["priority_score"] or 0
    return {
        "id": row["account_id"],
        "cells": {
            "Company": row["account_name"],
            "Stage": row["label"],
            "Attention points": str(points),
            "Trend": row["trend"] or "",
            "Confidence": row["confidence"] or "",
            "Attention": row["attention"] or "",
            "Tone": ui.tone_words(tone),
            "Next step": row["title"] or "",
        },
        "stage_colour": ui.STAGE_COLORS.get(row["stage"], "#aab2bd"),
        "share": 0 if high == low else max(0, min(100, round(100 * (points - low) / (high - low)))),
        "trend_look": ui.TREND_LOOK.get(row["trend"] or "", ("", ""))[0],
        "attention_look": ui.ATTENTION_LOOK.get(row["attention"] or "", ""),
    }


def table(conn, review: str, user: dict, info: dict, query: str = "", act_now: bool = False, only_files: bool = False, owner: str = EVERYONE) -> dict:
    dates = reviews(conn)
    base = {"review": review, "dates": [{"review": day, "short": short_date(day, dates[-1]), "words": ui.long_date(day)} for day in dates]}
    rows = access.visible(user, pipeline_rows(conn, review))
    if not rows:
        return base | {"empty": NOT_YOURS}
    everyone = access.scope(user) == "all"
    ids = {row["account_id"] for row in rows}
    from_files = {key: value for key, value in (info.get("from_files") or {}).items() if key in ids}
    owners = [EVERYONE, *sorted({row["owner"] for row in rows if row["owner"]}), NO_OWNER] if everyone else []
    chosen = owner if owner in owners else EVERYONE
    only_files = only_files and bool(from_files)
    shown = [row for row in rows if query.lower() in row["account_name"].lower()]
    if chosen == NO_OWNER:
        shown = [row for row in shown if not row["owner"]]
    elif chosen != EVERYONE:
        shown = [row for row in shown if row["owner"] == chosen]
    if act_now:
        shown = [row for row in shown if row["attention"] == "Act now"]
    if only_files:
        shown = [row for row in shown if row["account_id"] in from_files]
    shown.sort(key=lambda row: (-(row["priority_score"] or 0), row["account_name"]))
    tones = account_tones(conn, review)
    scores = [row["priority_score"] or 0 for row in rows] or [0]
    low, high = min(0, *scores), max(scores) or 1
    counts = Counter(row["stage"] for row in rows)
    total = sum(counts.values()) or 1

    def line(row: dict) -> dict:
        found = cells(row, tones.get(row["account_id"]), low, high)
        if everyone:
            found["cells"]["Account leader"] = row["owner"] or NO_OWNER
        if from_files:
            found["cells"]["From your files"] = from_files.get(row["account_id"], "")
        return found

    return base | {
        "title": f"{len(rows)} companies on {ui.long_date(review)}" if everyone else f"Your {len(rows)} companies on {ui.long_date(review)}",
        "stages": [
            {"stage": stage, "label": stage_label(stage), "n": counts[stage], "inside": str(counts[stage]) if counts[stage] / total * 100 > 3 else "", "colour": ui.STAGE_COLORS[stage], "light": stage in ui.LIGHT_STAGES}
            for stage in ui.STAGE_ORDER
            if counts.get(stage)
        ],
        "search": {"label": "Search companies", "placeholder": "Company name", "value": query},
        "act_now": {"label": "Act now only", "on": act_now},
        "files": {"label": "Only companies from your files", "on": only_files} if from_files else None,
        "owner": {"label": "Account leader", "options": owners, "chosen": chosen} if everyone else None,
        "columns": list(COLUMNS) + (["Account leader"] if everyone else []) + (["From your files"] if from_files else []),
        "help": HELP,
        "rows": [line(row) for row in shown],
        "shown": f"{len(shown)} shown, most attention points first." if shown else "",
        "none": "" if shown else NO_MATCH,
    }
