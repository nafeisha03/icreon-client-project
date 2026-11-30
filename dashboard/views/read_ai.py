"""Read the new notes with AI, as plain data for the page (Today, under the week's data).

The rules read a note only by the sentences in config/notes_phrases.yaml, so a note written in other words is kept
and shown but counts for nothing. The AI notes reader (calder_abm/ai_reader.py) can read such a note, with an exact
quote, and code checks every answer; the rules still decide (AGENTS.md). Nothing is sent before the person presses
the button that carries the cost, and only the notes reader runs live: the next-step drafts replay their saved
answers (CALDER_AI_STEPS=reader, calder_abm/ai_mode.py). Never a key value here, only whether one is set."""

from __future__ import annotations

from dashboard import access, book

LABEL = "Read the new notes with AI"
NOTHING_ADDED = ""
ALL_READ = "Every note in the added files and every note written here was read: by the rules, or by a saved AI answer. Nothing is left to read."
NO_KEY = "No key is on this computer, so the AI cannot read here."
# said when the card's heading is pointed at; the card itself says what is waiting and what it costs
MORE = "The AI reads a note only with an exact quote from it. Code checks every answer, and the rules still decide."
CONFIRM = "Spend up to {cost} and read {what} with AI?"
YES = "Yes, read with AI"
NO = "No"
AFTER = "The list was built again with the answers."
HINT = "On a company with new records, Ask answers again from them."


def notes_words(count: int) -> str:
    return "1 note" if count == 1 else f"{count} notes"


def box(user: dict) -> dict | None:
    """What the page shows: how many added notes the rules could not read and have no saved answer, whether the AI
    can read them from this computer, and the button with the cost. None for a person who adds nothing, or when
    nothing was added yet."""
    from dashboard import open_data

    if not access.can_add(user) or not book.manifest().get("sets") or not book.book_db().exists():
        return None
    state = open_data.ai_state()
    out: dict = {"label": LABEL, "model": state["model"], "ready": bool(state["ready"]), "count": 0, "line": "", "why": "", "button": "", "cost": "", "confirm": "", "yes": YES, "no": NO, "hint": HINT, "more": MORE}
    try:
        row = open_data.ai_estimate(book.book_db())["rows"][0]  # the notes reader; the drafts are not sent
    except Exception as exc:  # noqa: BLE001  (no model chosen, or a settings problem: the page says so and offers nothing)
        out["why"] = str(exc)
        return out
    count = int(row["count"])
    out["count"] = count
    if not count:
        out["line"] = ALL_READ
        return out
    what = notes_words(count)
    out["line"] = f"{what} {'is' if count == 1 else 'are'} in words the rules do not know, so {'it counts' if count == 1 else 'they count'} for nothing yet."
    cost = f"about ${row['cost']:.3f}"
    out["cost"] = cost
    if not state["ready"]:
        out["why"] = NO_KEY
        return out
    out["button"] = f"Read {'it' if count == 1 else 'them'} with AI ({cost})"
    out["confirm"] = CONFIRM.format(cost=cost, what=what)
    return out


def said(conn) -> dict:
    """What the page says after the read, from the list that was built again: the reader's own count line."""
    from calder_abm.ai_reader import quality_line

    return {"label": "Read with AI.", "after": f"{quality_line(conn)} {AFTER}", "hint": HINT, "lines_title": "", "lines": []}
