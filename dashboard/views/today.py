"""The week's data, for both dashboards: the data package to add, a file of one's own, what is said after a file was
added, Start again, and what went back.

A file goes through the same intake and the same build as on Open data (dashboard/open_data.py, dashboard/book.py),
with the AI off. Each added file is a data set of its own under supplied/; the demonstration files are never
touched (AGENTS.md rules 13, 24 and 26). Nothing here decides a stage, a step or an order.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from calder_abm.config_loader import load_all
from calder_abm.paths import PROJECT
from dashboard import access, book, ui
from dashboard.views.words import FILE_WORD_ONE, FILE_WORDS, a_or_an, name_list, plural

# Said wherever data is added: a saved answer fits the records it was written from, and no others.
ASK_AGAIN = "On a company with new records, Ask answers again from them."
PACKAGE = "This week's data package"
ADD_PACKAGE = "Add the data package"
ALL_ADDED = "Every data package is on the list."
OWN = "Add a file of your own"
OWN_NOTE = "A CSV or Excel export. It is read by the same rules as every other file."
OWN_BUTTON = "Add to the account list"
START_AGAIN = "Start again"
TAKE_ALL = "Take every added file off the list"
CONFIRM = "Take everything that was added off the list? This cannot be undone."
YES = "Yes, take them all off"
NO = "Keep them"
READ_LINES = "What was read, line by line"
SUFFIXES = (".csv", ".xlsx", ".xlsm")


def package_folder() -> Path:
    return PROJECT / ((load_all()["today"].get("data_packages") or {}).get("folder") or "Data packages")


def packages() -> list[tuple[str, Path]]:
    """The data packages in the folder that are not on the list yet, in the order of their names (each name starts
    with its date, so that is the order of the weeks)."""
    from dashboard import open_data

    folder = package_folder()
    if not folder.is_dir():
        return []
    added = {name for run in open_data.list_runs() for name in run["files"]}
    files = sorted(path for path in folder.iterdir() if path.suffix.lower() in SUFFIXES and not path.name.startswith((".", "~")))
    return [(path.name, path) for path in files if open_data._safe_name(path.name) not in added]


def package_words(name: str) -> str:
    """A data package in words: "2026-11-16 Week 1.xlsx" is "Week 1, November 16, 2026"."""
    stem = Path(name).stem
    found = re.match(r"(\d{4}-\d{2}-\d{2})[ _-]+(.+)$", stem)
    return f"{found.group(2)}, {ui.long_date(found.group(1))}" if found else stem


FITS_NO_MORE = "The AI's proposal does not fit these files any more. Choose the files again and ask again."


def keep_headings(inbox: Path, confirmed: dict, by: str) -> None:
    """Write the headings a person confirmed beside the files they are for (calder_abm/intake.py reads them).
    Each one must carry the seal this service put on it when it checked the model's proposal for a table with
    exactly these headings (dashboard/headings.py); anything else is refused and nothing is kept."""
    from calder_abm import intake
    from dashboard import headings, open_data

    tables = {table["name"]: table for table in intake.screen(inbox, {})}
    kept = {}
    for name, given in confirmed.items():
        table = tables.get(name)
        if table is None or not isinstance(given, dict) or not headings.sealed(name, table["headings"], given, given.get("seal")):
            raise open_data.OpenDataError(FITS_NO_MORE)
        kept[name] = {"kind": given["kind"], "columns": given["columns"], "by": by, "proposed_by": headings.model_id()}
    if kept:
        (inbox / intake.HEADINGS_FILE).write_text(json.dumps(kept, indent=1, ensure_ascii=False), encoding="utf-8")


def add(files: list[tuple[str, bytes]], folder: str, by: str, confirmed: dict | None = None) -> dict:
    """Copy the files to a data set of their own, read them with the AI off and build the one list again.
    Returns what the page shows afterwards. Files that built nothing are removed again, and the error is raised.
    confirmed: headings the person confirmed for tables the rules do not know, each with its seal."""
    from dashboard import open_data

    inbox = None
    try:
        inbox = open_data.save_uploads(files, by=by) if files else open_data.copy_folder(Path(folder), by=by)
        if confirmed:
            keep_headings(inbox, confirmed, by)
        result = open_data.open_folder(inbox, ai=False)
        info = book.rebuild()
    except (open_data.OpenDataError, book.BookError):
        if inbox is not None:
            open_data.discard_unbuilt(inbox)  # files that built nothing are not left on the computer
        raise
    stamp = Path(result["folder"]).parent.name
    return {
        "coverage": result["coverage"],
        "label": open_data.label_for(Path(result["db"])),
        "many": len(files or []) > 1,
        "added": next((item for item in (info or {}).get("sets", []) if item["stamp"] == stamp), None),
    }


def said(result: dict) -> dict:
    """What the page says after a file was added: the data set's name, the sentence after it, and what was read,
    line by line."""
    cov = result["coverage"]
    read = f"{plural(cov['files_read'], 'table', 'tables')} read, {plural(cov['rows_used'], 'row', 'rows')} used."
    after = [f"{'were' if result.get('many') else 'was'} added: {read}"]
    # only what was left out is said: a count of nothing is not a sentence worth reading
    left_out = [
        f"{cov['files_refused']} {'table was' if cov['files_refused'] == 1 else 'tables were'} not read" if cov["files_refused"] else "",
        f"{cov['rows_not_used']} {'row was' if cov['rows_not_used'] == 1 else 'rows were'} not used" if cov["rows_not_used"] else "",
    ]
    if any(left_out):
        after.append(" and ".join(part for part in left_out if part) + ".")
    info = book.manifest() if book.current_db() == book.book_db() else {}
    after += [line for line in (book.moved_line(info), book.held_line(info)) if line]
    # the hint is its own field: the old pages say it after the sentence, the React pages say it on the company's page
    return {"label": result["label"], "after": " ".join(after), "hint": ASK_AGAIN, "lines_title": READ_LINES, "lines": list(cov["files"]) + list(cov["missing"])}


def added_runs() -> list[dict]:
    from dashboard import open_data

    return [run for run in open_data.list_runs() if run["built"]]


def start_again_what(runs: list[dict]) -> str:
    return f"All {len(runs)} data sets were" if len(runs) > 1 else f"'{runs[0]['label']}' was"


def take_off(runs: list[dict], what: str) -> dict:
    """Take data sets off the list and build it again from what is left. Returns what went back, both sides being
    the rules' own answers (book.went_back). Errors are raised to the caller."""
    from dashboard import open_data

    before = book.snapshot()
    for run in runs:
        open_data.delete_run(run["root"])
    book.rebuild()
    return {"what": what, **book.went_back(before, book.snapshot())}


def went_back(gone: dict) -> dict:
    """What went back after data sets were taken off the list, in words."""
    lines = [f"{gone['what']} taken off the list, and the list was built again from what is left."]
    if gone["last_was"] != gone["last_now"]:
        first = ui.long_date(gone["last_was"]) if gone["last_was"][:4] != gone["last_now"][:4] else ui.long_date(gone["last_was"]).rsplit(",", 1)[0]
        lines.append(f"The review date went back from {first} to {ui.long_date(gone['last_now'])}.")
    else:
        lines.append(f"The review date is still {ui.long_date(gone['last_now'])}.")
    changed = gone["changed"]
    lines.append(f"{len(changed)} {'company is' if len(changed) == 1 else 'companies are'} different now:" if changed else "No company's stage, attention or next step is different.")
    items = [
        {"name": item["name"], "text": f"was {item['was']}, now {item['now']}." if item["was"] != item["now"] else f"still {item['now']}; its attention or next step is different."}
        for item in changed[:12]
    ]
    left = f"{len(gone['gone'])} {'company that came' if len(gone['gone']) == 1 else 'companies that came'} from those files left the list: {name_list(gone['gone'])}." if gone["gone"] else ""
    return {"title": "What went back", "text": " ".join(lines), "items": items, "more": f"And {len(changed) - 12} more." if len(changed) > 12 else "", "left": left}


def box(user: dict) -> dict | None:
    """The week's data on Today, for a person whose role adds files or starts again: the box Add new data (any
    file; dashboard/views/add_data.py), the next data package, Start again, and the line that says the review
    date moved. None for anyone else."""
    if not access.can_add(user) and not access.can_start_again(user):
        return None
    out: dict = {"package": None, "all_added": "", "add": None, "start_again": None}
    if access.can_add(user):
        waiting = packages()
        if waiting:
            out["package"] = {"label": PACKAGE, "name": waiting[0][0], "words": package_words(waiting[0][0]), "button": ADD_PACKAGE}
        elif package_folder().is_dir():
            out["all_added"] = ALL_ADDED
        from dashboard.views import add_data

        out["add"] = add_data.box()
    runs = added_runs() if access.can_start_again(user) else []
    if runs:
        out["start_again"] = {
            "label": START_AGAIN,
            "text": f"{len(runs)} {'data set was' if len(runs) == 1 else 'data sets were'} added to the list. Starting again takes every added file "
            "and every note written here off the list. The demonstration list is not touched.",
            "button": TAKE_ALL,
            "confirm": CONFIRM,
            "yes": YES,
            "no": NO,
        }
    info = book.manifest() if book.current_db() == book.book_db() else {}
    out["moved"] = book.moved_line(info)
    return out


def fresh_words(names: list[str]) -> tuple[str, str]:
    """The title of the card about added files, and what its comparison is with: files added on Open data, notes
    written on a company's page, or both."""
    from dashboard import write_back

    notes = write_back.label()
    if notes in names and len(names) > 1:
        return "New records from the files that were added and the notes written here", "before any file was added or any note was written"
    if notes in names:
        return "New records from the notes written here", "before any note was written"
    return "New records from the files that were added", "before any file was added"


def fresh_line(item: dict, review: str) -> str:
    """One company's records from the added files and what is different because of them, in plain words
    (AGENTS.md rule 21: it never says why a company moved)."""
    row, old = item["row"], item["before"]
    said = []
    if item["new"]:
        said.append(f"New on the list, from {name_list(item['labels'])}.")
    total = sum(kind["n"] for kind in item["counted"])
    if total:
        kinds = [
            f"{a_or_an(FILE_WORD_ONE.get(kind['kind'], 'record'))} dated {ui.long_date(kind['newest'])}"
            if kind["n"] == 1
            else f"{kind['n']} {FILE_WORDS.get(kind['kind'], 'records')}, the newest dated {ui.long_date(kind['newest'])}"
            for kind in item["counted"]
        ]
        said.append(f"{total} new {'record' if total == 1 else 'records'}: {name_list(kinds)}.")
    if item["later"]:
        n = item["later"]
        said.append(f"{n} new {'record is' if n == 1 else 'records are'} dated after {ui.long_date(review)}. {'It is' if n == 1 else 'They are'} stored and not counted on this date.")
    if old is not None:
        if "stage" in item["changed"]:
            said.append(f"It moved from {old['label']} to {row['label']}.")
        if "confidence" in item["changed"]:
            said.append(f"Confidence went from {old['confidence']} to {row['confidence']}.")
        if "title" in item["changed"]:
            said.append(f"The next step is now: {row['title'] or 'No action was chosen.'}")
        elif "who" in item["changed"]:
            said.append(f"The next step is the same, and it now names {row['who'] or 'nobody'}.")
        if not [name for name in ("stage", "confidence", "title", "who") if name in item["changed"]]:
            said.append(f"Nothing changed: it is still at {row['label']}, and the next step is the same.")
    elif not item["new"]:
        said.append(f"It is at {row['label']}.")
    return " ".join(said)
