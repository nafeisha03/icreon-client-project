"""Write back after the call: a note a person types on a company's page.

The note is saved as one row of notes.csv in a data set of its own under supplied/ ("Notes written in the
dashboard"). It is never written into the demonstration files. From there it goes the way of every other
note: the same intake reads the file, the same phrase list reads the words, and the one account list is
built again by the same rules. A stage or a next step changes only if those rules say so.

This module decides nothing. It checks who may write, saves the row, asks for the build, and reports
what the rules answered before and after.

The demonstration ends on the last review date (config/scenario.yaml). A record dated later is stored
and never counted, so a note is dated on that day or earlier, back to the day after the review date
before it, and it counts as received on the day it is dated.
"""

from __future__ import annotations

import csv
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from calder_abm.config_loader import load_all
from calder_abm.util import loads, long_date
from dashboard import access, book, open_data

# The columns of notes.csv, as the intake knows them (config/source_mappings.yaml).
FIELDS = ["note_id", "company_name", "person_name", "role", "occurred_at", "received_at", "body", "author", "opportunity_id"]
# What the rules answer for a company. These are compared before and after a note.
COMPARED = [
    ("label", "Stage"),
    ("trend", "Trend"),
    ("confidence", "Confidence"),
    ("attention", "Attention"),
    ("priority_score", "Attention points"),
    ("title", "Next step"),
    ("who", "Who"),
]


class WriteBackError(Exception):
    """The note was not saved or not deleted. The message is safe to show."""


def settings() -> dict:
    return load_all()["write_back"]


def label() -> str:
    return settings()["data_set"]["label"]


def outcomes() -> list[str]:
    """What the picker offers, in the order of config/write_back.yaml."""
    return [item["label"] for item in settings()["outcomes"]]


def root(runs_dir: Path | None = None) -> Path:
    """The folder of the data set that holds the notes written here. Always under supplied/."""
    return (runs_dir or open_data.runs_root()) / settings()["data_set"]["folder"]


def _file(runs_dir: Path | None = None) -> Path:
    return root(runs_dir) / "inbox" / "notes.csv"


def read(runs_dir: Path | None = None) -> list[dict]:
    """Every note written here, oldest first, as the rows of its file."""
    path = _file(runs_dir)
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _write(rows: list[dict], runs_dir: Path | None = None) -> None:
    path = _file(runs_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    (root(runs_dir) / "label.txt").write_text(label(), encoding="utf-8")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") or "" for name in FIELDS})


def may_write(user: dict, row: dict) -> bool:
    """An account leader writes only on a company whose owner on the target list is them."""
    return access.can_write(user) and access.owns(user, row.get("owner"))


def window(dates: list[str], review: str) -> tuple[str, str] | None:
    """The first and the last day a note may carry, or None when notes cannot be written on this review date.

    Notes are written on the last review date only: that is the demonstration's "today".
    """
    if not dates or review != dates[-1]:
        return None
    first = (date.fromisoformat(dates[-2]) + timedelta(days=1)).isoformat() if len(dates) > 1 else review
    return first, review


def compose(text: str, outcome: str = "") -> str:
    """The note as it is saved: the person's own words on one line, then the outcome's sentence if one was
    picked and the words do not already say it."""
    body = " ".join("".join(ch for ch in (text or "") if ch.isprintable() or ch.isspace()).split())
    if outcome:
        sentence = next((item["sentence"] for item in settings()["outcomes"] if item["label"] == outcome), "")
        if not sentence:
            raise WriteBackError("That outcome is not one of the words the rules know.")
        if sentence.rstrip(".").lower() not in body.lower():
            if body and body[-1] not in ".!?":
                body += "."
            body = f"{body} {sentence}".strip()
    return body


def snapshot(conn, account_id: str, review: str) -> dict:
    """What the rules say about one company on one review date: the answers that are compared, the
    confidence checks that apply, and the questions still open. Read from the database, nothing added."""
    from dashboard import ui
    from dashboard.queries import pipeline_rows, statements

    row = next((item for item in pipeline_rows(conn, review) if item["account_id"] == account_id), None)
    if row is None:
        return {}
    said = statements(conn, account_id, review)
    shot = {name: row.get(name) for name, _words in COMPARED}
    shot["checks"] = [ui.plain(item["text"]) for item in said if (item.get("rule_id") or "").startswith(("CONF-", "INS-"))]
    shot["questions"] = list(dict.fromkeys(ui.plain(item["text"]) for item in said if item["kind"] == "UNKNOWN"))
    return shot


def changes(before: dict, after: dict) -> list[dict]:
    """Each compared answer, as it was and as it is now. Nothing is left out because it stayed the same."""
    return [{"what": words, "was": before.get(name), "now": after.get(name), "changed": before.get(name) != after.get(name)} for name, words in COMPARED]


def _build(runs_dir: Path | None) -> None:
    """The same two steps as adding a file on Open data: the intake reads the folder with the AI off,
    then the one list is built again. No model is called: the list is never built live from here."""
    open_data.open_folder(_file(runs_dir).parent, ai=False)
    book.rebuild(runs_dir)


def _restore(rows: list[dict], runs_dir: Path | None) -> None:
    """Put the notes back as they were after a build that failed."""
    try:
        if rows:
            _write(rows, runs_dir)
            _build(runs_dir)
        else:
            shutil.rmtree(root(runs_dir), ignore_errors=True)
            book.rebuild(runs_dir)
    except (open_data.OpenDataError, book.BookError):
        pass


def save(conn, user: dict, row: dict, dates: list[str], review: str, text: str, day: str, outcome: str = "", runs_dir: Path | None = None) -> dict:
    """Save one note on the company in row, then have the rules read it. Returns what to show afterwards.

    conn is the list as it is now; the company's answers are read from it before anything is written.
    """
    if not may_write(user, row):
        raise WriteBackError("You can write a note only on a company you look after.")
    span = window(dates, review)
    if span is None:
        raise WriteBackError(f"Notes are written on the last review date, {long_date(dates[-1]) if dates else 'which is not set'}. Choose it in the sidebar first.")
    day = str(day or "")[:10]
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise WriteBackError("Pick the date of the call.") from exc
    if not span[0] <= day <= span[1]:
        raise WriteBackError(
            f"The date has to be between {long_date(span[0])} and {long_date(span[1])}. "
            f"This demonstration ends on {long_date(span[1])}, and a later note would be stored but never counted."
        )
    body = compose(text, outcome)
    if not body:
        raise WriteBackError("Type what happened, or pick an outcome.")
    limit = int(settings().get("max_chars") or 1200)
    if len(body) > limit:
        raise WriteBackError(f"The note is {len(body)} characters long. Keep it under {limit}.")
    rows = read(runs_dir)
    taken = {item["note_id"] for item in rows}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    note_id = f"{settings()['note_id_prefix']}-{stamp}"
    extra = 2
    while note_id in taken:
        note_id = f"{settings()['note_id_prefix']}-{stamp}-{extra}"
        extra += 1
    before = snapshot(conn, row["account_id"], review)
    new = {
        "note_id": note_id,
        "company_name": row["account_name"],
        "person_name": "",
        "role": "",
        "occurred_at": day,
        "received_at": day,
        "body": body,
        "author": user.get("name") or "",
        "opportunity_id": "",
    }
    _write(rows + [new], runs_dir)
    try:
        _build(runs_dir)
    except (open_data.OpenDataError, book.BookError) as exc:
        _restore(rows, runs_dir)
        raise WriteBackError(f"The note could not be read into the list, so it was not kept. ({exc})") from exc
    return {"kind": "saved", "account_id": row["account_id"], "note_id": note_id, "day": day, "body": body, "review": review, "before": before}


def delete(conn, user: dict, note_id: str, review: str, runs_dir: Path | None = None) -> dict:
    """Take one note back, then build the list again without it. Only the person who wrote it may."""
    rows = read(runs_dir)
    mine = next((item for item in rows if item["note_id"] == note_id), None)
    if mine is None:
        raise WriteBackError("That note is not among the notes written here.")
    if not access.can_write(user) or (mine.get("author") or "") != (user.get("name") or ""):
        raise WriteBackError("Only the person who wrote a note can delete it.")
    found = conn.execute("SELECT account_id FROM accounts WHERE account_name = ?", (mine["company_name"],)).fetchone()
    account_id = found[0] if found else ""
    before = snapshot(conn, account_id, review) if account_id else {}
    left = [item for item in rows if item["note_id"] != note_id]
    try:
        if left:
            _write(left, runs_dir)
            _build(runs_dir)
        else:
            shutil.rmtree(root(runs_dir))
            book.rebuild(runs_dir)
    except (open_data.OpenDataError, book.BookError, OSError) as exc:
        _restore(rows, runs_dir)
        raise WriteBackError(f"The note could not be deleted. The list was left as it was. ({exc})") from exc
    return {"kind": "deleted", "account_id": account_id, "note_id": note_id, "day": mine["occurred_at"], "body": mine["body"], "review": review, "before": before}


def notes_on(conn, account_id: str, review: str, runs_dir: Path | None = None) -> list[dict]:
    """The notes written here about one company that had been written by the review date, oldest first,
    each with what the phrase list read in it. Read from the list's own database, so it is what the rules saw."""
    written = {item["note_id"]: item for item in read(runs_dir)}
    if not written:
        return []
    model = load_all()["signal_by_id"]
    out = []
    for row in conn.execute(
        """
        SELECT r.record_id, substr(r.occurred_at, 1, 10) AS day, r.attributes_json
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'note' AND m.account_id = ?
          AND substr(r.occurred_at, 1, 10) <= ? AND substr(COALESCE(r.received_at, r.occurred_at), 1, 10) <= ?
        ORDER BY r.occurred_at, r.record_id
        """,
        (account_id, review, review),
    ):
        attrs = loads(row["attributes_json"]) or {}
        note_id = attrs.get("source_id") or ""
        if note_id not in written:
            continue
        read_as = []
        for finding in conn.execute("SELECT category, signal_type, sentence FROM notes_findings WHERE record_id = ? ORDER BY finding_id", (row["record_id"],)):
            read_as.append({
                "category": finding["category"],
                "sentence": finding["sentence"] or "",
                "step": (model.get(finding["signal_type"]) or {}).get("label") or "",
            })
        out.append({
            "note_id": note_id,
            "record_id": row["record_id"],
            "day": row["day"],
            "author": attrs.get("detail") or written[note_id].get("author") or "",
            "body": attrs.get("note_body") or "",
            "read_as": read_as,
        })
    return out


def reading_lines(note: dict) -> list[str]:
    """What the readers did with a note, in plain words: one line for each sentence they stopped at."""
    nothing = "The rules found no step they know in this note. It is kept on the record and counts for nothing."
    lines = []
    for item in note.get("read_as") or []:
        quote = f"“{item['sentence']}”"
        kind = item["category"]
        if kind == "matched":
            lines.append(f"{quote} was read as a step the rules know: {item['step'].lower() or 'a known step'}.")
        elif kind == "ai_matched":
            lines.append(f"{quote} was read by AI as a step the rules know: {item['step'].lower() or 'a known step'}. It needs review.")
        elif kind in ("hedged", "ai_hedged"):
            lines.append(f"{quote} names a step but doubts it, so it was not counted.")
        elif kind in ("denied", "ai_negated"):
            lines.append(f"{quote} names a step but says it has not happened, so it was not counted.")
        elif kind == "conditional":
            lines.append(f"{quote} ties a step to a condition, so it was not counted.")
        # "unmatched", and the AI reader's own bookkeeping (no saved answer, an answer that failed its check), say nothing here
    return list(dict.fromkeys(lines)) or [nothing]
