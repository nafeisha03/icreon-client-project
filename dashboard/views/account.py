"""A company's page as plain data: its labels, the next step, the three actions (Prepare the call, Ask AI about this
company, Write back what happened), the questions to confirm, and what Write back said.

The words are the Streamlit page's (app.py, _account, _write_back, _write_back_result); every answer is the rules'
own, and a note is read by the same rules as every other note (AGENTS.md rules 19, 22 and 29). Nothing here decides
a stage or a step, and nothing calls a model.
"""

from __future__ import annotations

from calder_abm.config_loader import load_all
from dashboard import access, book, ui
from dashboard.queries import (
    account_tones,
    newer_records,
    pipeline_rows,
    reviews,
    statements,
)
from dashboard.views.words import short_date

QUESTIONS_SHOWN = 3
ACTIONS = {"call": "Prepare the call", "ask": "Ask AI", "write": "Write back what happened", "notes": "Notes written at the firm"}
NO_OUTCOME = "No outcome to add"
NO_OWNER = "No owner named"
CLOSED_STAGES = ("Signed Agreement", "Lost")
TONE_LOOK = {"Positive": "good", "Negative": "bad", "Mixed": "warn", "Neutral": ""}
TONE_GLYPH = {"Warming": "▲", "Cooling": "▼", "Steady": "▶"}


def rows_for(conn, user: dict, review: str) -> list[dict]:
    return access.visible(user, pipeline_rows(conn, review))


def choose(conn, user: dict, review: str) -> dict:
    """The companies this person may open, by name, and the one the page opens first (ABC Corp when it is theirs,
    as on the dashboard)."""
    rows = sorted(rows_for(conn, user, review), key=lambda row: row["account_name"])
    first = next((row for row in rows if row["account_name"] == "ABC Corp"), rows[0] if rows else None)
    return {"companies": [{"id": row["account_id"], "name": row["account_name"]} for row in rows], "first": first["account_id"] if first else None}


def chips(conn, row: dict, review: str, user: dict, info: dict) -> list[dict]:
    """The labels under the company's name, in the rules' words. A colour never stands alone: each chip has its words."""
    from dashboard import write_back

    look, glyph = ui.TREND_LOOK.get(row["trend"] or "", ("", "·"))
    out = [
        {"text": row["label"], "dot": ui.STAGE_COLORS.get(row["stage"], "#aab2bd")},
        {"text": row["trend"] or "No trend", "look": look, "glyph": glyph},
        {"text": "Insufficient evidence", "look": "outline"} if row["confidence"] == "Insufficient evidence" else {"text": f"{row['confidence'] or ''} confidence"},
        {"text": row["attention"] or "", "look": ui.ATTENTION_LOOK.get(row["attention"] or "", "")},
    ]
    tone = account_tones(conn, review).get(row["account_id"])
    if tone and tone.get("direction"):
        tone_look = "warn" if tone["direction"] == "Cooling" and tone["tone"] != "Negative" else TONE_LOOK.get(tone["tone"], "")
        out.append({"text": f"Tone: {tone['tone'].lower()}, {tone['direction'].lower()}", "look": tone_look, "glyph": TONE_GLYPH.get(tone["direction"], ""), "title": "A reading of the words, not evidence"})
    if not row["on_target_list"]:
        out.append({"text": "Not on the original target list", "look": "outline"})
    from_files = (info.get("from_files") or {}).get(row["account_id"])
    joined = (info.get("joined") or {}).get(row["account_id"]) or []
    if from_files:
        out.append({"text": f"From your files: {from_files}", "look": "files"})
    elif [name for name in joined if name != write_back.label()]:
        out.append({"text": "Records from your files", "look": "files"})
    elif joined:
        out.append({"text": "A note written here", "look": "files"})
    if access.scope(user) == "all":
        out.append({"text": f"Account leader: {row['owner'] or NO_OWNER}", "look": "outline"})
    return out


def write_back_part(conn, row: dict, review: str, user: dict, dates: list[str]) -> dict | None:
    """Write back what happened: the form when a note may be written on this date, and the notes written at the firm
    on this company, each with what the rules read in it. None when there is nothing to show."""
    from dashboard import write_back

    may = write_back.may_write(user, row)
    notes = write_back.notes_on(conn, row["account_id"], review)
    if not may and not notes:
        return None
    span = write_back.window(dates, review)
    form = None
    if may and span:
        form = {
            "label": "What happened on the call?",
            "placeholder": "For example: Walked the General Counsel through the terms. Legal has no more comments.",
            "max_chars": int(write_back.settings().get("max_chars") or 1200),
            "day_label": "Date of the call",
            "day": span[1],
            "first_day": span[0],
            "last_day": span[1],
            "outcome_label": "Outcome, in words the rules know (optional)",
            "outcomes": [NO_OUTCOME, *write_back.outcomes()],
            "outcome_help": "The sentence you pick is added to the end of your note. The rules read it like any other note.",
            "note": f"Date it on or before {ui.long_date(span[1])}.",
            "button": "Save the note",
            "again": "Write another note",
        }
    return {
        "form": form,
        "elsewhere": f"Notes are written on the last review date, {ui.long_date(dates[-1])}." if may and not span else "",
        "last": dates[-1],
        "notes_title": "Notes written at the firm on this company" if notes else "",
        "notes": [
            {
                "id": note["note_id"],
                "head": f"{ui.long_date(note['day'])} · written at the firm by {note['author'] or 'a person not named'}",
                "body": note["body"],
                "read_as": " ".join(write_back.reading_lines(note)),
                "mine": bool(may and note["author"] == user.get("name")),
            }
            for note in notes
        ],
        "delete": "Delete",
    }


def written(conn, row: dict, review: str, result: dict) -> dict:
    """What the rules answered for this company before the note was saved or deleted, and what they answer now."""
    from dashboard import write_back

    before = result.get("before") or {}
    after = write_back.snapshot(conn, row["account_id"], review)
    saved = result.get("kind") == "saved"
    items = write_back.changes(before, after) if before else []
    changed = [item for item in items if item["changed"]]

    def shown(value) -> str:
        # a step is written as a sentence; its full stop is dropped so the line ends once
        return str(value if value not in (None, "") else "Not named").rstrip(".")

    lines = [
        {"what": item["what"], "text": f"was {shown(item['was'])}, now {shown(item['now'])}." if item["changed"] else f"{shown(item['now'])}.", "same": "" if item["changed"] else "The same as before.", "changed": item["changed"]}
        for item in items
    ]
    extra = []
    if saved:
        mine = next((note for note in write_back.notes_on(conn, row["account_id"], review) if note["note_id"] == result.get("note_id")), None)
        if mine:
            extra.append({"title": "What the rules read in your note.", "text": " ".join(write_back.reading_lines(mine))})
    new_checks = [text for text in after.get("checks") or [] if text not in (before.get("checks") or [])]
    old_checks = [text for text in before.get("checks") or [] if text not in (after.get("checks") or [])]
    if new_checks:
        extra.append({"title": "Why the confidence is what it is now.", "text": " ".join(new_checks)})
    if old_checks:
        extra.append({"title": "No longer said about the confidence.", "text": " ".join(old_checks)})
    answered = [text for text in before.get("questions") or [] if text not in (after.get("questions") or [])]
    asked = [text for text in after.get("questions") or [] if text not in (before.get("questions") or [])]
    if answered:
        extra.append({"title": "No longer an open question.", "text": " ".join(answered)})
    if asked:
        extra.append({"title": "A new open question.", "text": " ".join(asked)})
    if not items:
        count = ""
    elif changed:
        count = f"{len(changed)} of {len(items)} answers changed. The written rules decided each one."
    else:
        count = "Nothing the rules decide changed."
    return {
        "head": "Your note was saved, and the list was built again." if saved else "Your note was deleted, and the list was built again without it.",
        "count": count,
        "items": lines,
        # the React page shows the answers that changed and folds the rest under these words
        "same_title": f"{len(items) - len(changed)} {'answer is' if len(items) - len(changed) == 1 else 'answers are'} the same as before" if len(items) > len(changed) else "",
        "extra": extra,
    }


def page(conn, user: dict, account_id: str, review: str, info: dict) -> dict | None:
    """The company's page on one review date, top to bottom; None when the person may not open this company."""
    from dashboard import ask, write_back

    dates = reviews(conn)
    row = next((item for item in rows_for(conn, user, review) if item["account_id"] == account_id), None)
    if row is None:
        return None
    notes = []
    if row["land_expand_note"]:
        notes.append(row["land_expand_note"])
    newer = newer_records(conn, account_id) if review == dates[-1] else 0
    said = statements(conn, account_id, review)
    questions = list(dict.fromkeys(ui.plain(item["text"]) for item in said if item["kind"] == "UNKNOWN"))
    actions = ["call"]
    if ask.may_ask(user, row):
        actions.append("ask")
    if write_back.may_write(user, row):
        actions.append("write")
    elif write_back.notes_on(conn, account_id, review):
        actions.append("notes")
    return {
        "id": account_id,
        "name": row["account_name"],
        "review": review,
        "review_words": ui.long_date(review),
        "dates": [{"review": day, "short": short_date(day, dates[-1]), "words": ui.long_date(day)} for day in dates],
        "chips": chips(conn, row, review, user, info),
        "notes": notes,
        "newer": {
            "title": "Newer records are on file",
            "text": f"{newer} {'record is' if newer == 1 else 'records are'} dated after {ui.long_date(review)}, the last review date. "
            f"{'It is' if newer == 1 else 'They are'} not counted on this page, so the stage and the next step below may be out of date. "
            "Read the newer records before you act.",
        }
        if newer
        else None,
        "next": {
            "label": "Next step",
            "step": row["title"] or "No action was chosen.",
            "who": row["who"] or "Not named",
            "channel": row["channel"] if row["channel"] and row["channel"] != "None" else "",
            "why": row["reason"] or "",
        },
        "actions": [{"key": key, "label": ACTIONS[key]} for key in actions],
        "questions": {
            "title": "Questions to confirm before you call",
            "shown": questions[:QUESTIONS_SHOWN],
            "more": questions[QUESTIONS_SHOWN:],
            "more_label": f"{len(questions) - QUESTIONS_SHOWN} more",
        }
        if questions and row["stage"] not in CLOSED_STAGES
        else None,
        "call": {"note": "One page with what this page shows on this date. Print it from inside the sheet, or download it.", "download": "Download the call sheet"},
        "write": write_back_part(conn, row, review, user, dates),
        "info_moved": book.moved_line(info),
    }


def outcome_ok(outcome: str) -> bool:
    from dashboard import write_back

    return outcome in ("", NO_OUTCOME, *write_back.outcomes())


def settings_max_chars() -> int:
    return int((load_all().get("write_back") or {}).get("max_chars") or 1200)
