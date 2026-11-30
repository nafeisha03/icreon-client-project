"""Add new data, as plain data for the page (Today): the words of the box, what the tool can read in the chosen
files before anything is added (the screening), and what the AI proposes for a table the rules do not know.

The screening is the intake's own dry run (calder_abm/intake.py, screen): the same recognition and the same row
checks as when the files are added, with nothing built and nothing written. A table the rules do not know can be
put to the model (dashboard/headings.py): it sees the headings only, answers with a choice, code checks the choice,
and the person says yes or no. Nothing here decides a stage, a step or an order.
"""

from __future__ import annotations

import re

from calder_abm import intake
from dashboard import headings
from dashboard.views.words import name_list, plural

TITLE = "Add new data"
CHOOSE = "Choose files"
FORMATS = "CSV or Excel"
ADD = "Add to the list"
CANCEL = "Cancel"
SCREEN_TITLE = "What the tool can read"
READ, PART, NOT_READ = "Read", "Read in part", "Not read"
ASK_NOTE = "The AI sees the headings only, never the data."
USE = "Read it this way"
NOTHING = "Nothing in these files can be read yet."
NO_HEADINGS = "Its first row looks like data, not headings. Add a row of headings and choose it again."
SHOWN = 12  # headings named on the page for a table that was not read
NOTHING_MORE = "AI: nothing more can be read from it."
NONE_OF_THEM = "AI: it is none of the exports the tool reads."
SUFFIXES = (".csv", ".xlsx", ".xlsm")
_COUNTS = re.compile(r"\d+ rows? used\. \d+ rows? not used\.")


def box() -> dict:
    """The words of the box, before a file is chosen, and what it says while it works."""
    return {
        "title": TITLE,
        "choose": CHOOSE,
        "formats": FORMATS,
        "types": list(SUFFIXES),
        "busy": {"reading": "Reading your files…", "asking": "Asking the AI…", "adding": "Adding to the list…"},
    }


def _plain(table: dict, line: str) -> str:
    """A report line without the table's name in front of it."""
    lead = f"- {table['name']}: "
    return line[len(lead) :] if line.startswith(lead) else line.lstrip("- ")


def _column_words(kind: str, columns: list[str], known: dict) -> list[str]:
    labels = (known.get(kind) or {}).get("columns") or {}
    return [(labels.get(column) or {}).get("label") or column for column in columns]


def _why_not(table: dict, known: dict) -> str:
    """One short sentence for a table the rules did not read."""
    if not table.get("table"):
        return _plain(table, table["lines"][-1]) if table.get("lines") else "It is not a table this tool reads."
    if table.get("nearest") and table.get("missing"):
        missing = name_list(_column_words(table["nearest"], table["missing"], known))
        return f"Closest to {intake._label(table['nearest'])}, but no heading says {missing}."
    if headings.first_row_is_data(table):
        return NO_HEADINGS
    if table.get("headings"):
        return "Its headings fit no export the tool knows."
    return _plain(table, table["lines"][-1]) if table.get("lines") else "It could not be read."


def _lines(table: dict) -> list[str]:
    """What the report says about a table that was read, without the lines its head already says."""
    out = []
    for line in table["lines"]:
        text = _plain(table, line)
        if text.startswith("read as ") or _COUNTS.fullmatch(text):
            continue
        if text.startswith("unused headings: "):
            names = text[len("unused headings: ") :].rstrip(".")
            text = f"Not used: {names}."
        else:
            text = text[:1].upper() + text[1:]
        out.append(text)
    return out


def _head(table: dict, known: dict) -> str:
    label = (known.get(table["kind"]) or {}).get("label") or intake._label(table["kind"])
    used = plural(table["rows_used"], "row", "rows")
    return f"{label} · {used}" + (f", {table['rows_not_used']} not used" if table["rows_not_used"] else "")


def _state(table: dict) -> str:
    if not table.get("kind"):
        return "not_read"
    return "part" if table["rows_not_used"] or table["unused"] else "read"


def _its_headings(table: dict) -> list[str]:
    """For a table that was not read: the headings it has, which are all the AI would be sent. None for a table
    whose first row is data: that row is not repeated on the page and is never sent."""
    names = list(table.get("headings") or [])
    if not table.get("table") or not names or headings.first_row_is_data(table):
        return []
    more = f" and {len(names) - SHOWN} more" if len(names) > SHOWN else ""
    return [f"Headings: {', '.join(names[:SHOWN])}{more}."]


def table_view(table: dict, known: dict) -> dict:
    state = _state(table)
    return {
        "name": table["name"],
        "state": state,
        "word": {"read": READ, "part": PART, "not_read": NOT_READ}[state],
        "head": _head(table, known) if table.get("kind") else _why_not(table, known),
        "lines": _lines(table) if table.get("kind") else _its_headings(table),
        "ai": None,
    }


def proposal_view(table: dict, given: dict, after: dict, known: dict, saved: bool, model: str) -> dict:
    """What the model proposes for one table, in the page's words, and what the rules would then read."""
    kind = known[given["kind"]]
    by_heading: dict[str, list[str]] = {}
    for heading, column in given["columns"]:
        by_heading.setdefault(heading, []).append(column)
    pairs = [{"heading": heading, "label": name_list(_column_words(given["kind"], columns, known))} for heading, columns in by_heading.items()]
    left = [heading for heading in table["headings"] if heading not in by_heading]
    return {
        "head": f"AI reads it as {kind['label']}",
        "from": headings.settings()["words"]["saved"] if saved else model,
        "pairs": pairs,
        "unused": f"Not used: {name_list(left)}." if left else "",
        "result": _head(after, known) if after.get("kind") else _why_not(after, known),
        "lines": [line for line in _lines(after) if not line.startswith("Not used: ")] if after.get("kind") else [],
        "use": USE,
        "given": {"kind": given["kind"], "columns": given["columns"], "seal": headings.seal(table["name"], table["headings"], given)},
    }


def _reads_more(before: dict, after: dict) -> bool:
    """Does the proposal change what is read from this table? One that changes nothing is not offered."""
    return (before.get("kind"), before["rows_used"], before["rows_not_used"], list(before["unused"])) != (after.get("kind"), after["rows_used"], after["rows_not_used"], list(after["unused"]))


def screening(tables: list[dict], found: dict | None = None, after: list[dict] | None = None) -> dict:
    """The page model of the screening. tables: intake.screen() of the chosen files. found: what
    headings.propose() returned, when the model was asked or a saved answer fits. after: intake.screen() of the
    same files with the proposals applied."""
    known = headings.kinds()
    views = [table_view(table, known) for table in tables]
    proposals = (found or {}).get("proposals") or {}
    by_name = {table["name"]: table for table in (after or [])}
    words = headings.settings()["words"]
    answered = set(proposals) | set((found or {}).get("none") or []) | set((found or {}).get("same") or [])
    quiet = {"from": "", "pairs": [], "unused": "", "result": "", "lines": [], "use": "", "given": None}
    for table, view in zip(tables, views, strict=True):
        then = by_name.get(table["name"], table)
        if table["name"] in proposals and _reads_more(table, then):
            view["ai"] = proposal_view(table, proposals[table["name"]], then, known, bool((found or {}).get("saved")), (found or {}).get("model") or "")
        elif table["name"] in proposals or table["name"] in ((found or {}).get("same") or []):
            view["ai"] = {"head": NOTHING_MORE, **quiet}
        elif table["name"] in ((found or {}).get("none") or []):
            view["ai"] = {"head": NONE_OF_THEM, **quiet}
    readable = [table for table in tables if table.get("kind")]
    usable = bool(readable) or any(view["ai"] and view["ai"]["given"] for view in views)
    out: dict = {
        "title": SCREEN_TITLE,
        "tables": views,
        "ask": None,
        "no_ai": "",
        "problem": "",
        "add": {"button": ADD, "cancel": CANCEL, "ready": usable, "why": "" if usable else NOTHING},
    }
    if found is not None and found.get("status") == "failed":
        out["problem"] = words["failed"]
    elif found is not None and found.get("status") == "unavailable" and found.get("why") and (found.get("calls") or found.get("asked")):
        out["problem"] = found["why"]
    waiting = [table for table in headings.asked(tables) if table["name"] not in answered]
    if waiting and not out["problem"]:
        state = headings.state()
        if state["ready"]:
            cost = headings.estimate(waiting)["cost"]
            price = f"about ${cost:.3f}" if cost >= 0.0005 else "under $0.001"
            what = "it" if len(waiting) == 1 else f"{len(waiting)} of them"
            out["ask"] = {"button": f"Ask AI how to read {what} ({price})", "note": ASK_NOTE, "cost": price}
        else:
            out["no_ai"] = "The AI can propose how to read " + ("it" if len(waiting) == 1 else "them") + ", but no key is on this computer."
    return out
