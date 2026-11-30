"""One command for a folder of supplied files. The demonstration stays untouched."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from calder_abm import excel
from calder_abm.config_loader import load_all
from calder_abm.paths import PROJECT, data_root
from calder_abm.util import long_date, norm_name, parse_date

_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# A day followed by a time of day, as CRM exports write it: 2026-03-25 14:30:00 or 2026-03-26T09:00:00Z.
_ISO_DAY_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:?\d{2})?$")
# A fee as a person types it, in US dollars: $410,000 or 410,000.00 or 410k or 1.2m. Anything else is not
# read: another currency sign would be shown as dollars, and "about 400k" is not a number.
_FEE = re.compile(r"^(?:usd|us\$|\$)?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([km])?\s*(?:usd)?$", re.IGNORECASE)


class IntakeError(Exception):
    """The folder cannot be run. The message is safe to print."""


class _Unreadable(Exception):
    """The file is not text this tool can read. The message is one report line."""


class _Source:
    """One table to read: a CSV file, or one worksheet of an Excel workbook."""

    def __init__(self, name: str, lookup: str, read, kind: str = "file", hint: str = ""):
        self.name = name  # what the report calls it
        self.lookup = lookup  # the file name it is looked up by among the supported export names
        self.read = read  # () -> (headings, rows, what had to be said about how it was saved)
        self.kind = kind  # "file" or "sheet", for the report's words
        self.hint = hint  # added to the line that says it was not recognised


def run(folder: Path, out: Path | None = None, keep_rows: bool = False) -> str:
    """keep_rows=True also keeps the accepted rows, one file per kind, in <out>/rows. The Open data page adds
    those rows to the one account list (dashboard/book.py)."""
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise IntakeError(f"The folder is not here: {folder}")
    _refuse_demo(folder)
    out = (out.expanduser().resolve() if out else folder.parent / "out")
    if out == folder or folder in out.parents:
        raise IntakeError("The output folder must sit outside the folder of supplied files.")
    cfg = load_all()
    mappings = cfg["source_mappings"]
    intake = mappings.get("intake") or {}
    files = mappings["files"]
    lines = [
        f"Folder: {folder}",
        f"Output: {out}",
        "This run did not use the demonstration files.",
        "",
        "Files",
    ]
    tables, staged, companies = _read_folder(folder, intake, files, confirmed_headings(folder))
    for table in tables:
        lines.extend(table["lines"])
    used = sum(len(rows) for rows in staged.values())
    if used == 0:
        raise IntakeError("\n".join(lines + ["", "No usable rows were found. Nothing was built, and no missing value was filled in."]))
    conflict = _account_id_conflict(staged.get("target_accounts.csv") or [])
    if conflict:
        raise IntakeError("\n".join(lines + ["", conflict]))
    return _publish(out, staged, files, cfg, lines, companies, keep_rows)


# Beside the files of one added data set: the headings a person confirmed for a table the rules did not know
# (dashboard/headings.py asks; a person says yes). A name that starts with a dot is never read as a table.
HEADINGS_FILE = ".headings.json"
# The one pair of columns a single heading may serve: a table with one date says when a thing happened, and the
# same day is taken as the day it was logged.
ONE_DATE = ("occurred_at", "received_at")


def confirmed_headings(folder: Path) -> dict:
    """The headings a person confirmed for tables in this folder: {table name: {"kind": the export it is read as,
    "columns": [[heading, column], ...], "by": who confirmed, "proposed_by": the model that proposed, or ""}}.
    Empty when the folder has none, or when the file cannot be read."""
    path = Path(folder) / HEADINGS_FILE
    if not path.is_file():
        return {}
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def headings_problem(fieldnames: list[str], given, intake: dict, files: dict) -> str:
    """Why these confirmed headings cannot be used for a table with these headings; empty when they can.
    The same check is made when a model proposes them (dashboard/headings.py) and again here, when they are read."""
    if not isinstance(given, dict) or given.get("kind") not in (intake.get("essential") or {}) or given.get("kind") not in files:
        return "the export it should be read as is not one this tool reads"
    pairs = given.get("columns")
    if not isinstance(pairs, list) or not pairs or not all(isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(item, str) for item in pair) for pair in pairs):
        return "no heading was given"
    columns = files[given["kind"]]["columns"]
    by_heading: dict[str, list[str]] = {}
    for heading, column in pairs:
        if heading not in fieldnames:
            return f"the table has no heading {heading}"
        if column not in columns:
            return f"{column} is not a column of {_label(given['kind'])}"
        by_heading.setdefault(heading, []).append(column)
    targets = [column for _heading, column in pairs]
    twice = sorted({column for column in targets if targets.count(column) > 1})
    if twice:
        return f"two headings were given for {', '.join(twice)}"
    for heading, served in by_heading.items():
        if len(served) > 1 and sorted(columns[name] for name in served) != sorted(ONE_DATE):
            return f"the heading {heading} was given for more than one column"
    kept = [name for name in fieldnames if name not in by_heading]
    clash = sorted({name for name in kept if _norm_heading(name) in {_norm_heading(column) for column in targets}})
    if clash:
        return f"the table already has a heading {', '.join(clash)}"
    present = {columns[column] for column in targets}
    header_to_source = _header_map(given["kind"], files[given["kind"]], intake)
    present |= {columns[header_to_source[_norm_heading(name)]] for name in kept if _norm_heading(name) in header_to_source}
    essential = list((intake.get("essential") or {}).get(given["kind"], []))
    missing = [name for name in essential if _logical_name(columns, name) not in present]
    if missing:
        return f"{', '.join(missing)} is missing"
    return ""


def _with_headings(source: _Source, pairs: list) -> _Source:
    """The same table with each confirmed heading renamed to the supported column it stands for. A heading that
    serves two columns (ONE_DATE) is written twice. Nothing else about the table changes."""
    by_heading: dict[str, list[str]] = {}
    for heading, column in pairs:
        by_heading.setdefault(heading, []).append(column)

    def read():
        fieldnames, rows, said = source.read()
        names = [target for name in fieldnames for target in by_heading.get(name, [name])]
        renamed = [{target: row.get(name) for name in fieldnames for target in by_heading.get(name, [name])} for row in rows]
        return names, renamed, said

    return _Source(source.name, source.lookup, read, source.kind, source.hint)


def _read_folder(folder: Path, intake: dict, files: dict, confirmed: dict | None = None) -> tuple[list[dict], dict[str, list[dict]], list[str]]:
    """Every table in the folder as the rules read it, in order: (tables, the accepted rows by export, the companies
    named on a target list). Each table says its report lines, the export it was read as ("" when it was not read),
    how many rows were used and not used, its headings and the ones that were not used. Nothing is written."""
    aliases = intake.get("file_aliases") or {}
    confirmed = confirmed or {}
    tables: list[dict] = []
    staged: dict[str, list[dict]] = {}
    companies: list[str] = []
    seen_names: set[str] = set()
    for path in _inputs(folder):
        for source in _sources(path, intake, files):
            if isinstance(source, str):  # a line about something that is not read at all
                tables.append({"name": source[2:].split(": ", 1)[0], "lines": [source], "kind": "", "rows_used": 0, "rows_not_used": 0, "headings": [], "unused": [], "table": False, "confirmed": False, "source": None, "nearest": "", "missing": []})
                continue
            entry = {"name": source.name, "lines": [], "kind": "", "rows_used": 0, "rows_not_used": 0, "headings": [], "unused": [], "table": True, "confirmed": False, "source": source, "nearest": "", "missing": []}
            tables.append(entry)
            try:
                entry["headings"] = list(source.read()[0])
            except (_Unreadable, OSError, UnicodeDecodeError, csv.Error):
                entry["headings"] = []
            given = confirmed.get(source.name)
            canonical = ""
            recognised = False
            if given is not None:
                problem = headings_problem(entry["headings"], given, intake, files)
                if problem:
                    entry["lines"].append(f"- {source.name}: the confirmed headings do not fit this table ({problem}). It was read by the rules alone.")
                    given = None
                else:
                    canonical = given["kind"]
                    entry["confirmed"] = True
            if given is None:
                canonical = aliases.get(source.lookup, source.lookup if source.lookup in files else "")
                if not canonical and intake.get("recognise_by_headings"):
                    closest: dict = {}
                    canonical, why = _recognise(source, intake, files, closest)
                    recognised = bool(canonical)
                    entry.update(closest)
                    if why:
                        entry["lines"].append(f"- {source.name}: {why}")
                if not canonical:
                    if not intake.get("recognise_by_headings"):
                        entry["lines"].append(f"- {source.name}: not a supported export name. It was not read.")
                    continue
            spec = files[canonical]
            reading = _with_headings(source, given["columns"]) if given is not None else source
            accepted, notes, info = _prepare(reading, canonical, spec, intake, seen_names, companies)
            first = f"- {source.name}: read as {_label(canonical)}."
            if given is not None and notes and notes[0] == first:
                said = name_list_plain([f"{heading} as {column}" for heading, column in given["columns"]])
                who = (given.get("by") or "").strip() or "a person"
                model = (given.get("proposed_by") or "").strip()
                how = f"by headings the AI proposed ({model}) and {who} confirmed" if model else f"by the headings {who} confirmed"
                notes[0] = f"- {source.name}: read as {_label(canonical)}, {how}: {said}."
            elif recognised and notes and notes[0] == first:
                notes = notes[1:]
            entry["lines"].extend(notes)
            if not info["read"] and info.get("missing"):
                entry.update({"nearest": canonical, "missing": info["missing"]})
            if info["read"]:
                entry.update({"kind": canonical, "rows_used": len(accepted), "rows_not_used": info["refused"], "unused": info["unknown"]})
            staged.setdefault(canonical, []).extend(accepted)
    return tables, staged, companies


def name_list_plain(items: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def screen(folder: Path, confirmed: dict | None = None) -> list[dict]:
    """What run() would read in this folder, table by table, without building or writing anything: the same
    recognition and the same row checks. confirmed: headings a person confirmed, as confirmed_headings() gives
    them; when it is left out, the folder's own are used."""
    folder = Path(folder).expanduser().resolve()
    if not folder.is_dir():
        raise IntakeError(f"The folder is not here: {folder}")
    mappings = load_all()["source_mappings"]
    intake = mappings.get("intake") or {}
    tables, _staged, _companies = _read_folder(folder, intake, mappings["files"], confirmed_headings(folder) if confirmed is None else confirmed)
    return tables


def _publish(out, staged, files, cfg, lines, companies, keep_rows: bool = False) -> str:
    """Build beside the output folder, then replace the last result only if every step works."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".calder-intake-", dir=out.parent) as temp_name:
        temp = Path(temp_name)
        staging = temp / "in"
        built = temp / "built"
        staging.mkdir()
        built.mkdir()
        for canonical, rows in staged.items():
            _write_canonical(staging / canonical, list(files[canonical]["columns"]), rows)
        db_path = built / "calder_abm.db"
        page = built / "Calder-Hollis-Partner-View.html"
        try:
            from calder_abm.pipeline import _build
            from calder_abm.partner_view import write_partner_view

            reviews = list(cfg["scenario"]["review_dates"])
            _build(staging, db_path, "supplied", reviews, cfg)
            write_partner_view(db_path, page)
        except Exception as exc:
            raise IntakeError(_kept_message(exc)) from exc
        final_db = out / "calder_abm.db"
        final_page = out / "Calder-Hollis-Partner-View.html"
        lines.extend(_companies(companies))
        lines.extend(_after(db_path))
        lines.extend(
            [
                "",
                "Result",
                f"- The database is {final_db}.",
                f"- The page is {final_page}.",
                "- The demonstration database and the demonstration page were not changed.",
                "- Open the page in a browser, or point the dashboard at this folder with CALDER_DATA_DIR set to the output folder.",
            ]
        )
        text = "\n".join(lines) + "\n"
        report = built / "run_report.txt"
        report.write_text(text, encoding="utf-8")
        out.mkdir(parents=True, exist_ok=True)
        try:
            from calder_abm.publish import replace_together

            pairs = [
                (db_path, final_db),
                (page, final_page),
                (report, out / "run_report.txt"),
            ]
            if keep_rows:
                pairs += [(staging / canonical, out / "rows" / canonical) for canonical in sorted(staged)]
            replace_together(pairs)
        except Exception as exc:
            raise IntakeError(_kept_message(exc)) from exc
        if keep_rows:
            for old in (out / "rows").glob("*.csv"):
                if old.name not in staged:
                    old.unlink()
        return text


def _kept_message(exc: Exception) -> str:
    if isinstance(exc, sqlite3.IntegrityError) and "account_id" in str(exc):
        detail = "Two companies use the same account id."
    else:
        detail = "The files could not be read into a new result."
    return (
        f"{detail} Nothing was replaced, and the previous result was left as it was. "
        f"({type(exc).__name__}: {exc})"
    )


def _account_id_conflict(rows: list[dict]) -> str:
    names: dict[str, set[str]] = {}
    for row in rows:
        account_id = (row.get("account_id") or "").strip()
        company = (row.get("company_name") or "").strip()
        if not account_id or not company:
            continue
        names.setdefault(account_id, set()).add(company)
    problems = []
    for account_id, companies in sorted(names.items()):
        if len({norm_name(name) for name in companies}) > 1:
            shown = " and ".join(sorted(companies))
            problems.append(f'The account id "{account_id}" is used by {shown}.')
    if not problems:
        return ""
    return " ".join(problems) + " Nothing was built, and the previous result was left as it was."


def _refuse_demo(folder: Path) -> None:
    blocked = {
        (PROJECT / "data" / "raw").resolve(),
        (PROJECT / "data" / "clean").resolve(),
        (data_root() / "raw").resolve(),
        (data_root() / "clean").resolve(),
    }
    if folder in blocked:
        raise IntakeError(
            "This is the demonstration folder. Put supplied files in a different folder. "
            "The demonstration was not changed."
        )


def _inputs(folder: Path) -> list[Path]:
    return sorted(path for path in folder.iterdir() if path.is_file() and not path.name.startswith("."))


def _norm_heading(text: str) -> str:
    return " ".join(str(text or "").replace("\ufeff", "").strip().lower().split())


def _header_map(canonical: str, spec: dict, intake: dict) -> dict[str, str]:
    """Normalised heading -> source column, from the canonical names and the aliases."""
    aliases = (intake.get("column_aliases") or {}).get(canonical, {})
    columns = spec["columns"]
    header_to_source = {_norm_heading(source): source for source in columns}
    for header, source in aliases.items():
        if source in columns:
            header_to_source[_norm_heading(header)] = source
    return header_to_source


def _read_table(path: Path) -> tuple[list[str], list[dict], list[str]]:
    """Headings, rows, and what had to be said about how the file was saved.

    UTF-8 is read as it is. A file that Excel on Windows saved in Windows-1252, a UTF-16 file, and a file
    whose columns are separated by semicolons or tabs are read too, and the report says so. Bytes that are
    none of these are refused with a reason instead of a crash.
    """
    raw = path.read_bytes()
    said: list[str] = []
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise _Unreadable("the file is not text this tool can read. Save it as CSV UTF-8 and add it again. It was not read.") from exc
        said.append("saved as UTF-16. It was read that way.")
    elif b"\x00" in raw:
        raise _Unreadable("the file is not text this tool can read. Save it as CSV UTF-8 and add it again. It was not read.")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("cp1252")
            except UnicodeDecodeError as exc:
                raise _Unreadable("the file is not text this tool can read. Save it as CSV UTF-8 and add it again. It was not read.") from exc
            said.append("not saved as UTF-8. It was read as Windows-1252, the usual Excel format on Windows. Check any name with an accent.")
    first = text.split("\n", 1)[0]
    delimiter = ","
    if "," not in first and ";" in first:
        delimiter = ";"
        said.append("its columns are separated by semicolons. It was read that way.")
    elif "," not in first and "\t" in first:
        delimiter = "\t"
        said.append("its columns are separated by tabs. It was read that way.")
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    fieldnames = list(reader.fieldnames or [])
    return fieldnames, list(reader), said


def _sources(path: Path, intake: dict, files: dict) -> list:
    """The tables in one supplied file, in order. A CSV file is one table. An Excel workbook is one table
    for each visible worksheet. Whatever is not read at all comes back as its report line instead."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return [_Source(path.name, path.name, lambda: _read_table(path))]
    if suffix in excel.OLD_SUFFIXES:
        return [f"- {path.name}: an older Excel format. Save it as .xlsx or as CSV and add it again. It was not read."]
    if suffix not in excel.SUFFIXES:
        return [f"- {path.name}: not a supported file. Only CSV exports and Excel workbooks (.xlsx) are read. It was not read."]
    try:
        sheets = excel.read(path, int((intake.get("excel") or {}).get("max_unpacked_mb") or 200))
    except excel.WorkbookError as exc:
        return [f"- {path.name}: {exc}"]
    if not sheets:
        return [f"- {path.name}: the workbook has no worksheet. It was not read."]
    out: list = []
    for sheet in sheets:
        name = f"{path.name}, sheet {sheet['sheet']}"
        if sheet["skip"]:
            out.append(f"- {name}: {sheet['skip']}")
            continue
        table = (sheet["fieldnames"], sheet["rows"], sheet["said"])
        out.append(
            _Source(
                name,
                _sheet_lookup(sheet["sheet"], intake, files),
                lambda table=table: table,
                kind="sheet",
                hint=" On a worksheet, the headings must be in the first row that is not empty.",
            )
        )
    return out


def _sheet_lookup(title: str, intake: dict, files: dict) -> str:
    """A worksheet named like a supported export ("Meetings", "Target accounts") is looked up as that file.
    Capital letters and spaces do not matter. Any other worksheet is recognised by its headings."""

    def plain(name: str) -> str:
        return re.sub(r"[\s_]+", "_", name.strip().lower())

    wanted = plain(title) + ".csv"
    for name in list(intake.get("file_aliases") or {}) + list(files):
        if plain(name) == wanted:
            return name
    return ""


def _recognise(source: _Source, intake: dict, files: dict, detail: dict | None = None) -> tuple[str, str]:
    """Which export kind a table of unknown name is, judged by its headings. Returns (canonical, report line).
    detail, when given, is filled with what a table that was not recognised came closest to: {"nearest": the
    export, "missing": the columns it lacks}."""
    kinds = list((intake.get("essential") or {}).keys())
    try:
        fieldnames = source.read()[0]
    except _Unreadable as exc:
        return "", str(exc)
    except (OSError, UnicodeDecodeError, csv.Error):
        return "", "the file could not be read as CSV. It was not read."
    if not fieldnames:
        return "", "the file has no headings. It was not read."
    scored = []
    for canonical in kinds:
        spec = files.get(canonical)
        if not spec:
            continue
        header_to_source = _header_map(canonical, spec, intake)
        mapped = [name for name in fieldnames if _norm_heading(name) in header_to_source]
        present = {spec["columns"][header_to_source[_norm_heading(name)]] for name in mapped}
        essential = [_logical_name(spec["columns"], name) for name in (intake.get("essential") or {}).get(canonical, [])]
        missing = [name for name, logical in zip((intake.get("essential") or {}).get(canonical, []), essential) if logical not in present]
        scored.append((len(mapped), -len(missing), canonical, missing))
    complete = sorted([row for row in scored if not row[3]], reverse=True)
    if complete:
        if len(complete) > 1 and complete[0][0] == complete[1][0]:
            names = " or ".join(_label(row[2]) for row in complete[:2])
            return "", f"its headings fit {names} equally well. Rename the {source.kind} to say which, or add a heading that only one has. It was not read."
        return complete[0][2], f"read as {_label(complete[0][2])}, recognised by its headings."
    nearest = sorted(scored, reverse=True)[0] if scored else None
    if detail is not None and nearest and nearest[0] > 0:
        detail.update({"nearest": nearest[2], "missing": list(nearest[3])})
    if nearest and nearest[0] > 0:
        return "", f"not recognised. Its headings come closest to {_label(nearest[2])}, but {', '.join(nearest[3])} is missing. Add that heading, or map one of its headings to it in config/source_mappings.yaml. It was not read.{source.hint}"
    return "", f"not recognised: none of its headings match a supported export. It was not read.{source.hint}"


def _prepare(path: _Source, canonical, spec, intake, seen_names, companies) -> tuple[list[dict], list[str], dict]:
    """path is the table being read; path.name is what the report calls it (a file, or a workbook and its sheet).
    Returns the accepted rows, the report lines, and {"read": whether the table was read at all, "refused": rows
    not used, "unknown": headings not used}."""
    unread = {"read": False, "refused": 0, "unknown": []}
    essential = list((intake.get("essential") or {}).get(canonical, []))
    columns = spec["columns"]
    header_to_source = _header_map(canonical, spec, intake)
    try:
        fieldnames, raw_rows, said = path.read()
    except _Unreadable as exc:
        return [], [f"- {path.name}: {exc}"], unread
    except (OSError, csv.Error):
        return [], [f"- {path.name}: the file could not be read as CSV. It was not read."], unread
    if not fieldnames:
        return [], [f"- {path.name}: the file has no headings. It was not read."], unread
    repeated = sorted({name for name in fieldnames if name and fieldnames.count(name) > 1})
    if repeated:
        named = ", ".join(repeated)
        return [], [f"- {path.name}: the heading {named} is repeated. The {path.kind} was not read."], unread
    # the rest of this function looks headings up by their normalised form
    header_to_source = {name: header_to_source[_norm_heading(name)] for name in fieldnames if _norm_heading(name) in header_to_source}
    unknown = [name for name in fieldnames if name not in header_to_source]
    present = {columns[header_to_source[name]] for name in fieldnames if name in header_to_source}
    essential_logical = [_logical_name(columns, name) for name in essential]
    missing_essential = [name for name, logical in zip(essential, essential_logical) if logical not in present]
    label = _label(canonical)
    if missing_essential:
        unread = {**unread, "missing": list(missing_essential)}
        named = ", ".join(missing_essential)
        return [], [f"- {path.name}: read as {label}. Missing {named}. The {path.kind} was not used, and nothing was filled in."], unread
    fee_missing = canonical in set(intake.get("fee_files") or []) and "fee" in columns.values() and "fee" not in present
    notes = [f"- {path.name}: read as {label}."]
    notes.extend(f"- {path.name}: {line}" for line in said)
    if fee_missing:
        notes.append(f"- {path.name}: the fee column is missing. Fees were not filled in.")
    if unknown:
        notes.append(f"- {path.name}: unused headings: {', '.join(unknown)}.")
    source_of = {logical_name: source for source, logical_name in columns.items()}
    accepted = []
    refused = 0
    timed = 0
    fees_read = 0
    for row in raw_rows:
        values = {source: "" for source in columns}
        conflict = _heading_conflict(fieldnames, header_to_source, row, values)
        if conflict:
            refused += 1
            notes.append(f"- {path.name}: {conflict} That row was not used.")
            continue
        logical = {logical_name: values.get(source, "") for source, logical_name in columns.items()}
        # A date written with a time of day keeps its day. Nothing else about a date is worked out.
        for name in ("occurred_at", "received_at"):
            day = _day_of_timestamp(logical.get(name) or "")
            if day and name in source_of:
                values[source_of[name]] = day
                logical[name] = day
                timed += 1
        # A fee typed with a currency sign, commas or a k/m ending is read as its number. A fee that is
        # not a number is left blank, and the report says which one.
        raw_fee = (logical.get("fee") or "").strip() if "fee" in source_of else ""
        if raw_fee:
            number = _fee_number(raw_fee)
            if number is None:
                notes.append(f'- {path.name}: the fee "{raw_fee}" could not be read as a dollar amount. It was left blank.')
                values[source_of["fee"]] = ""
                logical["fee"] = ""
            elif number != raw_fee:
                values[source_of["fee"]] = number
                logical["fee"] = number
                fees_read += 1
        reason = _row_problem(logical, essential_logical, canonical, seen_names)
        if reason:
            refused += 1
            if reason.startswith("duplicate"):
                notes.append(f"- {path.name}: {logical.get('account_name')} appeared again. The extra row was not used.")
            elif reason.startswith("date"):
                notes.append(f"- {path.name}: the date \"{reason.split(':', 1)[1]}\" is not YYYY-MM-DD. That row was not used.")
            else:
                notes.append(f"- {path.name}: a row is missing {reason}. That row was not used.")
            continue
        if canonical == "target_accounts.csv":
            name = logical.get("account_name") or ""
            seen_names.add(norm_name(name))
            companies.append(name)
        accepted.append(values)
    if timed:
        notes.append(f"- {path.name}: {timed} {'date' if timed == 1 else 'dates'} carried a time of day. The day was kept as written and the time was dropped.")
    if fees_read:
        notes.append(f"- {path.name}: {fees_read} {'fee was' if fees_read == 1 else 'fees were'} written with a currency sign, commas or a k or m ending. The number was read.")
    used_word = "row" if len(accepted) == 1 else "rows"
    refused_word = "row" if refused == 1 else "rows"
    notes.append(f"- {path.name}: {len(accepted)} {used_word} used. {refused} {refused_word} not used.")
    return accepted, notes, {"read": True, "refused": refused, "unknown": unknown}


def _heading_conflict(fieldnames, header_to_source, row, values) -> str:
    """Two supported headings for one field must not carry different values."""
    grouped: dict[str, list[tuple[str, str]]] = {}
    for header in fieldnames:
        if header not in header_to_source:
            continue
        source = header_to_source[header]
        grouped.setdefault(source, []).append((header, (row.get(header) or "").strip()))
    for source, pairs in grouped.items():
        distinct = []
        for _header, value in pairs:
            if value not in distinct:
                distinct.append(value)
        if len(distinct) > 1:
            shown = " and ".join(f'{header} is "{value}"' for header, value in pairs)
            return f"the headings disagree: {shown}."
        values[source] = pairs[0][1] if pairs else ""
    return ""


def _exact_day(raw: str) -> bool:
    text = raw.strip()
    return bool(_ISO_DAY.fullmatch(text) and parse_date(text) == text)


def _day_of_timestamp(raw: str) -> str:
    """The day of a date written as YYYY-MM-DD plus a time of day, else "".

    The day is kept exactly as written; a time zone is not applied. Every other way of writing a date
    (25/03/2026, Mar 27, 2026, 20260301) is still refused: it would have to be guessed.
    """
    match = _ISO_DAY_TIME.fullmatch(raw.strip())
    if not match:
        return ""
    day, hour, minute, second = match.group(1), int(match.group(2)), int(match.group(3)), int(match.group(4) or 0)
    if parse_date(day) != day or hour > 23 or minute > 59 or second > 59:
        return ""
    return day


def _fee_number(raw: str) -> str | None:
    """The fee as a plain number, the text unchanged when it already is one, or None when it is not a number."""
    text = raw.strip()
    try:
        if math.isfinite(float(text)):
            return text
        return None
    except ValueError:
        pass
    match = _FEE.fullmatch(text)
    if not match:
        return None
    try:
        amount = Decimal(match.group(1).replace(",", "") + (match.group(2) or ""))
    except InvalidOperation:
        return None
    amount *= {"k": 1000, "m": 1000000}.get((match.group(3) or "").lower(), 1)
    if amount == amount.to_integral_value():
        return str(int(amount))
    return format(amount.normalize(), "f")


def _logical_name(columns: dict, name: str) -> str | None:
    """Essential names in the config are source column names."""
    if name in columns:
        return columns[name]
    if name in columns.values():
        return name
    return None


def _row_problem(logical: dict, essential: list[str], canonical: str, seen_names: set[str]) -> str:
    for name in essential:
        if not (logical.get(name) or "").strip():
            return name
    for name in ("occurred_at", "received_at"):
        raw = (logical.get(name) or "").strip()
        if raw and not _exact_day(raw):
            return f"date:{raw}"
    if canonical == "target_accounts.csv":
        key = norm_name(logical.get("account_name"))
        if key and key in seen_names:
            return "duplicate"
    return ""


def _label(canonical: str) -> str:
    return {
        "target_accounts.csv": "the target list",
        "crm_opportunities.csv": "opportunities",
        "crm_activities.csv": "activities",
        "proposals.csv": "proposals",
        "notes.csv": "notes",
        "client_replies.csv": "client messages",
    }.get(canonical, canonical)


def _write_canonical(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def _companies(names: list[str]) -> list[str]:
    lines = ["", "Companies", f"- {len(names)} companies on the list."]
    for name in names:
        lines.append(f"- {name}")
    if not names:
        lines.append("- No company was on the target list.")
    return lines


_ISSUE_LABELS = {
    "NONSTANDARD_STATUS": "a client status was mapped, not guessed",
    "MISSING_OPPORTUNITY_ID": "a deal row had no opportunity id",
    "MISSING_CRM_STAGE": "a deal row had no stage",
    "MISSING_DATE": "a row had no usable date",
    "MISSING_LOSS_REASON": "a loss was recorded without a reason",
    "DUPLICATE_ROW": "a repeated row was not used",
    "UNRECOGNIZED_GEOGRAPHY": "a location was not a recognized country",
    "BOT_OPEN": "an email open came from a mail app or a bot, and is not counted as interest",
    "LATE_EVENT_LIST": "an event list arrived five or more days after the event",
    "UNKNOWN_COMPANY_WEB": "a website visit had no company name",
    "UNMATCHED": "a row could not be linked to a company",
    "UNMATCHED_ISP": "an internet-provider email was left unmatched",
    "UNMATCHED_PERSONAL_EMAIL": "a personal email was left unmatched",
    "FUZZY_NAME": "a company name was matched by a close spelling and marked probable",
    "NEEDS_REVIEW": "a company name was close to one on the list but not linked",
    "STALE_CONTACT": "a CRM contact is stale or has left",
    "UNKNOWN_FILE": "a file had no column map",
    "UNKNOWN_OPPORTUNITY_ID": "a record named a deal id that is not in the deal file",
    "UNKNOWN_ACTIVITY_TYPE": "an activity type the rules do not know made no signal",
    "UNKNOWN_PROPOSAL_EVENT": "a proposal event the rules do not know made no signal",
    "UNKNOWN_DEAL_STAGE": "a deal stage the rules do not know was kept as written and could not be compared with the evidence",
}
# For these, the run report also names the values, so a person knows what to map in value_aliases.
_ISSUE_VALUES = {
    "UNKNOWN_ACTIVITY_TYPE": r"The value '(.*?)' is not",
    "UNKNOWN_PROPOSAL_EVENT": r"The value '(.*?)' is not",
    "UNKNOWN_DEAL_STAGE": r"The value '(.*?)' is not",
    "UNKNOWN_OPPORTUNITY_ID": r"names deal (.*?), which",
}
# Only these have a place in the settings where a person can add the word.
_ISSUE_HAS_ALIAS = {"UNKNOWN_ACTIVITY_TYPE", "UNKNOWN_PROPOSAL_EVENT"}


def _after(db_path: Path) -> list[str]:
    from calder_abm.db import connect

    conn = connect(db_path)
    blanks = conn.execute(
        """
        SELECT COUNT(*) AS n FROM data_quality_issues
        WHERE issue_code = 'MISSING_PROFILE'
        """
    ).fetchone()["n"]
    counted = conn.execute(
        """
        SELECT issue_code, COUNT(*) AS n
        FROM data_quality_issues
        WHERE issue_code != 'MISSING_PROFILE'
        GROUP BY issue_code
        ORDER BY issue_code
        """
    ).fetchall()
    values: dict[str, list[str]] = {}
    for code, pattern in _ISSUE_VALUES.items():
        found = []
        for (detail,) in conn.execute("SELECT detail FROM data_quality_issues WHERE issue_code = ? ORDER BY issue_id", (code,)):
            match = re.search(pattern, detail or "")
            if match and match.group(1) not in found:
                found.append(match.group(1))
        values[code] = found
    late = after_last_review(conn)
    conn.close()
    lines = [
        "",
        "Missing",
        f"- {blanks} profile fields were blank on the target list. They were left blank.",
        "- A blank field was not filled with a guess.",
        "",
        "Logged problems",
    ]
    if late["count"]:
        lines.append(late["line"])
    if not counted:
        if not late["count"]:
            lines.append("- No other problem was logged.")
        return lines
    for row in counted:
        label = _ISSUE_LABELS.get(row["issue_code"], row["issue_code"])
        shown = values.get(row["issue_code"]) or []
        if shown:
            more = f", and {len(shown) - 5} more" if len(shown) > 5 else ""
            quoted = ", ".join(f"'{value}'" for value in shown[:5])
            hint = " If one should count, add it to value_aliases in config/source_mappings.yaml." if row["issue_code"] in _ISSUE_HAS_ALIAS else ""
            lines.append(f"- {row['n']}: {label}: {quoted}{more}.{hint}")
        else:
            lines.append(f"- {row['n']}: {label}.")
    return lines


def after_last_review(conn) -> dict:
    """Records that are dated, or arrived, after the last review date. They are stored but no page counts them:
    every page answers for one of the review dates in config/scenario.yaml, and nothing later is looked at."""
    last = conn.execute("SELECT MAX(review_date) FROM account_assessments").fetchone()[0]
    if not last:
        return {"count": 0, "last": "", "companies": [], "line": ""}
    rows = conn.execute(
        """
        SELECT COALESCE(a.account_name, r.account_name, '') AS name, COUNT(*) AS n
        FROM records r
        LEFT JOIN identity_matches m ON m.record_id = r.record_id
        LEFT JOIN accounts a ON a.account_id = m.account_id
        WHERE r.record_type NOT IN ('target_account', 'contact')
          AND (substr(r.occurred_at, 1, 10) > ? OR substr(COALESCE(r.received_at, r.occurred_at), 1, 10) > ?)
        GROUP BY 1
        ORDER BY n DESC, name
        """,
        (last, last),
    ).fetchall()
    count = sum(row["n"] for row in rows)
    companies = [(row["name"] or "no company named", row["n"]) for row in rows]
    shown = ", ".join(f"{name} ({n})" for name, n in companies[:8]) + (f", and {len(companies) - 8} more" if len(companies) > 8 else "")
    line = ""
    if count:
        line = (
            f"- {count} {'record is' if count == 1 else 'records are'} dated, or arrived, after {long_date(last)}, the last review date: {shown}. "
            f"{'It was' if count == 1 else 'They were'} stored but {'is' if count == 1 else 'are'} not counted on any page, so a company can look quieter than it is. "
            "The review dates are set in config/scenario.yaml."
        )
    return {"count": count, "last": last, "companies": companies, "line": line}


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if folder is None:
        print("Usage: python -m calder_abm.intake <folder>")
        print("Example: python -m calder_abm.intake practice/inbox")
        sys.exit(1)
    try:
        print(run(folder), end="")
    except IntakeError as exc:
        print(exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
