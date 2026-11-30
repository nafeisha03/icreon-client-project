"""One account list: the demonstration list plus every data set added on the Open data page.

The dashboard shows one list. With no files added it is the demonstration database. Once files are added,
the demonstration files are copied, the rows of every added data set are put after them, and the whole
list is built once with the same rules into supplied/_book/out. The demonstration folder and the
demonstration database are never changed, so the answer key still checks the demonstration alone.

How added rows are merged, each step written down in the report and the manifest:
- A company on an added target list that is already on the list (the same name after the usual name
  normalisation, or the same web domain) is not added twice. Its records join the company already there,
  under that company's name. Its profile fields stay as they are on the list.
- A row that is already in the files with the same values is not added twice (a re-uploaded export).
- An id already used by a different record (account, deal, activity, proposal or note) gets a suffix,
  "-F1" for the first data set added, and the change is logged in data_quality_issues as SUPPLIED_ID_RENAMED.
- Deleting a data set removes its files and builds the list again without it.

The list's "today" follows the data (config/today.yaml). The demonstration ends on its own last review date.
When added records are dated later, each day on which one starts to count becomes a review date of the list,
and the last one is the day of the newest record that was added, never later than the date on this computer.
Every page is then built as of that day, and the days before it stay on the list. The manifest says so under
"today", and a record dated later still is stored and not counted.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import sqlite3
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from calder_abm.config_loader import load_all
from calder_abm.paths import data_root
from calder_abm.util import norm_name

BOOK_NAME = "_book"
ID_COLUMNS = {"crm_activities.csv": "activity_id", "proposals.csv": "proposal_id", "notes.csv": "note_id"}
TARGETS = "target_accounts.csv"
OPPS = "crm_opportunities.csv"
AI_MARK = "read_with_ai.txt"


class BookError(Exception):
    """The list could not be built. The message is safe to show."""


def _runs_dir(runs_dir: Path | None) -> Path:
    if runs_dir is not None:
        return Path(runs_dir)
    from dashboard.open_data import runs_root

    return runs_root()


def book_dir(runs_dir: Path | None = None) -> Path:
    return _runs_dir(runs_dir) / BOOK_NAME


def demo_db() -> Path:
    return data_root() / "calder_abm.db"


def book_db(runs_dir: Path | None = None) -> Path:
    return book_dir(runs_dir) / "out" / "calder_abm.db"


def manifest(runs_dir: Path | None = None) -> dict:
    path = book_dir(runs_dir) / "out" / "manifest.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def current_db(runs_dir: Path | None = None) -> Path:
    """The database every page reads: the one list when files were added, else the demonstration."""
    db = book_db(runs_dir)
    if db.exists() and manifest(runs_dir).get("sets"):
        return db
    return demo_db()


def page_path(runs_dir: Path | None = None) -> Path:
    """The offline partner page for the list that is showing (the export)."""
    if current_db(runs_dir) == book_db(runs_dir):
        return book_dir(runs_dir) / "out" / "Calder-Hollis-Partner-View.html"
    from calder_abm.paths import partner_html_path

    return partner_html_path()


def read_with_ai(runs_dir: Path | None = None) -> bool:
    return (book_dir(runs_dir) / AI_MARK).exists()


def _default_mode(runs_dir: Path | None) -> str:
    """Saved mode when the list was read with AI once, or when the demonstration was built with saved answers."""
    if read_with_ai(runs_dir):
        return "saved"
    try:
        conn = sqlite3.connect(demo_db())
        try:
            drafts = conn.execute("SELECT COUNT(*) FROM ai_drafts").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        drafts = 0
    return "saved" if drafts else "off"


# ----------------------------------------------------------------------------- today follows the data


def clock() -> str:
    """The date on this computer, as YYYY-MM-DD. CALDER_TODAY replaces it (the tests set it)."""
    fixed = (os.environ.get("CALDER_TODAY") or "").strip()
    if fixed:
        return date.fromisoformat(fixed).isoformat()
    return datetime.now().astimezone().date().isoformat()  # the local date, as the person at this computer reads it


def latest_day(cfg: dict | None = None) -> str:
    """The latest day a record may carry and still be counted: the date on this computer, or the later
    day written as accept_until in config/today.yaml. CALDER_ACCEPT_UNTIL replaces that setting (the tests
    set it empty, so the date on the computer is the only limit)."""
    conf = (cfg or load_all())["today"]
    until = os.environ.get("CALDER_ACCEPT_UNTIL")
    until = str(conf.get("accept_until") or "").strip() if until is None else until.strip()
    return max(clock(), date.fromisoformat(until).isoformat()) if until else clock()


def count_day(occurred_at: str, received_at: str = "") -> str:
    """The first day a record counts: it has happened and it has arrived. Empty when it has no readable date."""
    happened = (occurred_at or "")[:10]
    arrived = (received_at or "")[:10] or happened
    try:
        date.fromisoformat(happened)
        date.fromisoformat(arrived)
    except ValueError:
        return ""
    return max(happened, arrived)


def review_dates(base: list[str], days: list[str], cfg: dict | None = None) -> tuple[list[str], dict]:
    """The review dates to build the list for, and what to say about them.

    base: the demonstration's review dates. days: the first day each added record counts.
    The dates are the demonstration's, plus every one of those days that is later than the demonstration's
    last date and not later than latest_day() (the newest days_kept of them). The last one is the day of
    the newest added record. Nothing here reads a rule or a company.
    """
    cfg = cfg or load_all()
    last = base[-1]
    cap = latest_day(cfg)
    follow = bool(cfg["today"].get("follow_added_files", True))
    within = sorted({day for day in days if last < day <= cap}) if follow else []
    dates = list(base) + within[-max(1, int(cfg["today"].get("days_kept") or 7)):]
    return dates, {
        "demo_last": last,
        "last": dates[-1],
        "moved": dates[-1] != last,
        "latest_day": cap,
        "held": sum(1 for day in days if day > dates[-1]),
        "next_held": min((day for day in days if day > dates[-1]), default=""),
    }


def moved_line(info: dict) -> str:
    """The sentence every page shows when the review date is later than the demonstration's. Empty otherwise."""
    from calder_abm.util import long_date

    today = (info or {}).get("today") or {}
    if not today.get("moved"):
        return ""
    old, new = today["demo_last"], today["last"]
    first = long_date(old) if old[:4] != new[:4] else long_date(old).rsplit(",", 1)[0]
    return f"Review date moved from {first} to {long_date(new)} because of the records added."


def held_line(info: dict) -> str:
    """What is said about added records dated after the review date. Empty when there are none."""
    from calder_abm.util import long_date

    today = (info or {}).get("today") or {}
    n = today.get("held") or 0
    if not n:
        return ""
    return (
        f"{n} added {'record is' if n == 1 else 'records are'} dated after {long_date(today['last'])}, the review date. "
        f"{'It is' if n == 1 else 'They are'} stored and not counted: the review date never moves past the date on this computer."
    )


# ----------------------------------------------------------------------------- reading the files


def _read(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def _write(path: Path, header: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") or "" for name in header})


def _val(row: dict, name: str) -> str:
    return str(row.get(name) or "").strip()


def _domain(value: str) -> str:
    text = (value or "").strip().lower()
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.startswith("www."):
        text = text[4:]
    return text.split("/")[0]


def _rows_for(run: dict) -> dict[str, list[dict]]:
    """The accepted rows of one added data set, by kind. A set opened before rows were kept is read again."""
    rows_dir = Path(run["root"]) / "out" / "rows"
    if not rows_dir.is_dir() or not any(rows_dir.glob("*.csv")):
        inbox = Path(run["root"]) / "inbox"
        if not inbox.is_dir():
            return {}
        from calder_abm.intake import IntakeError
        from calder_abm.intake import run as run_intake

        previous = os.environ.get("CALDER_AI")
        os.environ["CALDER_AI"] = "off"
        try:
            with tempfile.TemporaryDirectory(prefix=".calder-rows-", dir=Path(run["root"])) as temp:
                try:
                    run_intake(inbox, Path(temp) / "out", keep_rows=True)
                except IntakeError:
                    return {}
                rows_dir.mkdir(parents=True, exist_ok=True)
                for path in (Path(temp) / "out" / "rows").glob("*.csv"):
                    shutil.copy2(path, rows_dir / path.name)
        finally:
            if previous is None:
                os.environ.pop("CALDER_AI", None)
            else:
                os.environ["CALDER_AI"] = previous
    out = {}
    for path in sorted(rows_dir.glob("*.csv")):
        _header, rows = _read(path)
        out[path.name] = rows
    return out


# ----------------------------------------------------------------------------- merging


def merge(demo_source: Path, sets: list[dict], dest: Path) -> dict:
    """Write the demonstration files plus every set's rows to dest. Returns what happened, set by set.

    sets: [{"stamp", "label", "rows": {kind: [row, ...]}}], oldest first.
    """
    dest.mkdir(parents=True, exist_ok=True)
    cfg = load_all()
    mapping = cfg["source_mappings"]["files"]
    files: dict[str, dict] = {}
    for path in sorted(demo_source.glob("*.csv")):
        header, rows = _read(path)
        files[path.name] = {"header": header, "rows": rows}
    for kind in {kind for item in sets for kind in item["rows"]}:
        if kind not in files:
            files[kind] = {"header": list(mapping[kind]["columns"]), "rows": []}

    by_name: dict[str, str] = {}
    by_domain: dict[str, str] = {}
    account_ids: set[str] = set()
    for row in files.get(TARGETS, {}).get("rows", []):
        name = _val(row, "company_name")
        if not name:
            continue
        by_name.setdefault(norm_name(name), name)
        if _domain(_val(row, "website_domain")):
            by_domain.setdefault(_domain(_val(row, "website_domain")), name)
        if _val(row, "account_id"):
            account_ids.add(_val(row, "account_id"))
    opp_owner: dict[str, str] = {}
    for row in files.get(OPPS, {}).get("rows", []):
        if _val(row, "opportunity_id"):
            opp_owner.setdefault(_val(row, "opportunity_id"), norm_name(_val(row, "company_name")))
    used_ids = {kind: {_val(row, col) for row in files.get(kind, {}).get("rows", []) if _val(row, col)} for kind, col in ID_COLUMNS.items()}
    keys: dict[str, set] = {}

    def key_of(kind: str, row: dict) -> tuple:
        columns = [name for name in mapping[kind]["columns"] if name in files[kind]["header"]]
        return tuple(_val(row, name) for name in columns)

    def seen(kind: str) -> set:
        if kind not in keys:
            keys[kind] = {key_of(kind, row) for row in files[kind]["rows"]}
        return keys[kind]

    def day_of(kind: str, row: dict, logical: str) -> str:
        """The day in the column that holds this date for this kind of file."""
        for source, name in mapping[kind]["columns"].items():
            if name == logical:
                return _val(row, source)[:10]
        return ""

    def fresh(value: str, taken: set[str], index: int) -> str:
        candidate = f"{value}-F{index}"
        extra = 2
        while candidate in taken:
            candidate = f"{value}-F{index}-{extra}"
            extra += 1
        return candidate

    added_keys: set[str] = set()  # companies that came from added files, across every set so far
    results = []
    for index, item in enumerate(sets, start=1):
        added = skipped = 0
        new_companies: list[str] = []
        joined: list[str] = []
        renamed: list[dict] = []
        name_map: dict[str, str] = {}
        target_rows = item["rows"].get(TARGETS, [])
        for row in target_rows:
            row = dict(row)
            name = _val(row, "company_name")
            if not name:
                continue
            key = norm_name(name)
            domain = _domain(_val(row, "website_domain"))
            existing = by_name.get(key) or (by_domain.get(domain) if domain else None)
            if existing:
                name_map[key] = existing
                if existing not in joined:
                    joined.append(existing)
                skipped += 1  # the company is on the list already; its profile there is kept
                continue
            account_id = _val(row, "account_id")
            if account_id and account_id in account_ids:
                new_id = fresh(account_id, account_ids, index)
                renamed.append({"file": TARGETS, "what": "account id", "old": account_id, "new": new_id, "company": name})
                row["account_id"] = new_id
                account_id = new_id
            if account_id:
                account_ids.add(account_id)
            files[TARGETS]["rows"].append(row)
            seen(TARGETS).add(key_of(TARGETS, row))
            by_name[key] = name
            if domain:
                by_domain.setdefault(domain, name)
            new_companies.append(name)
            added_keys.add(key)
            added += 1
        opp_renames: dict[tuple[str, str], str] = {}
        touched: list[str] = []
        records: list[dict] = []  # every record this set added, with its company, its kind and its two dates
        for kind in sorted(item["rows"]):
            if kind == TARGETS:
                continue
            id_col = ID_COLUMNS.get(kind)
            for row in item["rows"][kind]:
                row = dict(row)
                company = _val(row, "company_name")
                key = norm_name(company)
                if key in name_map and company != name_map[key]:
                    row["company_name"] = name_map[key]
                    company = name_map[key]
                    key = norm_name(company)
                if key_of(kind, row) in seen(kind):
                    skipped += 1
                    continue
                opp = _val(row, "opportunity_id")
                # A company added from files cannot share a deal with another company. Rows that name a company
                # already on the list, or no listed company, keep the deal id as written; the usual rules judge them.
                if opp and opp in opp_owner and opp_owner[opp] != key and key in added_keys:
                    pair = (opp, key)
                    if pair not in opp_renames:
                        opp_renames[pair] = fresh(opp, set(opp_owner), index)
                        opp_owner[opp_renames[pair]] = key
                        renamed.append({"file": kind, "what": "deal id", "old": opp, "new": opp_renames[pair], "company": company})
                    row["opportunity_id"] = opp_renames[pair]
                    opp = opp_renames[pair]
                if id_col and _val(row, id_col) and _val(row, id_col) in used_ids[kind]:
                    new_id = fresh(_val(row, id_col), used_ids[kind], index)
                    renamed.append({"file": kind, "what": id_col.replace("_", " "), "old": _val(row, id_col), "new": new_id, "company": company})
                    row[id_col] = new_id
                if id_col and _val(row, id_col):
                    used_ids[kind].add(_val(row, id_col))
                if kind == OPPS and opp:
                    opp_owner.setdefault(opp, key)
                files[kind]["rows"].append(row)
                seen(kind).add(key_of(kind, row))
                added += 1
                listed = by_name.get(key)
                if listed and listed not in new_companies and listed not in touched:
                    touched.append(listed)
                records.append({
                    "company": listed or company,
                    "kind": kind,
                    "occurred_at": day_of(kind, row, "occurred_at"),
                    "received_at": day_of(kind, row, "received_at"),
                })
        results.append({
            "stamp": item["stamp"],
            "label": item["label"],
            "new": new_companies,
            "matched": sorted(joined),
            "joined": sorted(name for name in touched if name not in new_companies),
            "added_rows": added,
            "skipped_rows": skipped,
            "renamed": renamed,
            "records": records,
        })
    for kind, data in files.items():
        _write(dest / kind, data["header"], data["rows"])
    return {"sets": results}


def _renamed_issues(sets: list[dict]) -> list[dict]:
    issues = []
    for item in sets:
        for change in item["renamed"]:
            issues.append({
                "raw_id": None,
                "record_id": None,
                "issue_code": "SUPPLIED_ID_RENAMED",
                "severity": "note",
                "detail": (
                    f"In the files added as '{item['label']}', the {change['what']} {change['old']} ({change['company']}) "
                    f"was already used by another record. It was kept as {change['new']} so both records stay."
                ),
                "source_file": change["file"],
                "occurred_at": None,
            })
    return issues


# ----------------------------------------------------------------------------- building


def rebuild(runs_dir: Path | None = None, ai: str | None = None) -> dict | None:
    """Build the one list again from the demonstration files and every added data set.

    Returns the manifest, or None when no data set is left (the dashboard then shows the demonstration).
    ai: "off", "saved" or "live". Live is only passed by the Read with AI button, after the cost was shown
    and a person confirmed. By default the list is built in saved mode once it was read with AI.
    """
    from dashboard.open_data import list_runs

    root = book_dir(runs_dir)
    runs = [run for run in reversed(list_runs(runs_dir)) if run["built"]]
    if not runs:
        if root.exists():
            shutil.rmtree(root)
        return None
    demo_source = data_root() / "raw"
    if not (demo_source / TARGETS).exists():
        raise BookError("The demonstration files are not here. Run python -m calder_abm.pipeline first.")
    mode = ai or _default_mode(runs_dir)
    sets = [{"stamp": run["stamp"], "label": run["label"], "rows": _rows_for(run)} for run in runs]
    root.mkdir(parents=True, exist_ok=True)
    cfg = load_all()
    with tempfile.TemporaryDirectory(prefix=".calder-book-", dir=root) as temp_name:
        temp = Path(temp_name)
        source = temp / "in"
        built = temp / "built"
        built.mkdir()
        merged = merge(demo_source, sets, source)
        # today follows the data: one more review date when an added record is dated after the demonstration's last
        days = sorted(day for item in merged["sets"] for record in item["records"] for day in [count_day(record["occurred_at"], record["received_at"])] if day)
        reviews, today = review_dates(list(cfg["scenario"]["review_dates"]), days, cfg)
        today["days"] = sorted({day for day in days if day > today["demo_last"]})
        db_path = built / "calder_abm.db"
        page = built / "Calder-Hollis-Partner-View.html"
        previous = os.environ.get("CALDER_AI")
        os.environ["CALDER_AI"] = mode
        try:
            from calder_abm.partner_view import write_partner_view
            from calder_abm.pipeline import _build

            _build(source, db_path, "book", reviews, cfg, extra_issues=_renamed_issues(merged["sets"]))
            write_partner_view(db_path, page)
        except Exception as exc:  # the previous list stays as it was
            raise BookError(f"The list could not be built. The previous list was left as it was. ({type(exc).__name__}: {exc})") from exc
        finally:
            if previous is None:
                os.environ.pop("CALDER_AI", None)
            else:
                os.environ["CALDER_AI"] = previous
        info = _describe(db_path, merged["sets"], mode)
        info["today"] = today
        man = built / "manifest.json"
        man.write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
        report = built / "book_report.txt"
        report.write_text(report_text(info), encoding="utf-8")
        from calder_abm.publish import replace_together

        out = root / "out"
        replace_together([
            (db_path, out / "calder_abm.db"),
            (page, out / "Calder-Hollis-Partner-View.html"),
            (man, out / "manifest.json"),
            (report, out / "book_report.txt"),
        ])
    if mode == "live":
        (root / AI_MARK).write_text("This list was read with AI once. Later builds replay the saved answers.\n", encoding="utf-8")
    return info


def _describe(db_path: Path, sets: list[dict], mode: str) -> dict:
    conn = sqlite3.connect(db_path)
    try:
        ids = {}
        for account_id, name in conn.execute("SELECT account_id, account_name FROM accounts"):
            ids.setdefault(name, account_id)
        total = conn.execute("SELECT COUNT(*) FROM accounts WHERE on_target_list = 1").fetchone()[0]
    finally:
        conn.close()
    from_files: dict[str, str] = {}
    joined: dict[str, list[str]] = {}
    fresh: dict[str, list[dict]] = {}  # company -> the records the added files hold for it
    for item in sets:
        for name in item["new"]:
            if name in ids:
                from_files.setdefault(ids[name], item["label"])
        for name in item["joined"]:
            if name in ids and ids[name] not in from_files:
                joined.setdefault(ids[name], []).append(item["label"])
        for record in item.get("records") or []:
            if record["company"] in ids:
                fresh.setdefault(ids[record["company"]], []).append({
                    "label": item["label"],
                    "kind": record["kind"],
                    "occurred_at": record["occurred_at"],
                    "received_at": record["received_at"],
                })
    return {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "ai_mode": mode,
        "companies_on_list": total,
        "sets": [{key: value for key, value in item.items() if key != "records"} for item in sets],
        "from_files": from_files,
        "joined": joined,
        "fresh": fresh,
    }


def report_text(info: dict) -> str:
    lines = ["The one account list", ""]
    for item in info.get("sets", []):
        lines.append(f"{item['label']}")
        lines.append(f"- {_count(len(item['new']), 'new company', 'new companies')}: {_names(item['new'])}.")
        if item.get("matched"):
            lines.append(f"- {_count(len(item['matched']), 'company was', 'companies were')} already on the list; the list's profile was kept: {_names(item['matched'])}.")
        if item["joined"]:
            lines.append(f"- New records joined {_count(len(item['joined']), 'company', 'companies')} already on the list: {_names(item['joined'])}.")
        lines.append(f"- {_count(item['added_rows'], 'row', 'rows')} added. {_count(item['skipped_rows'], 'row was', 'rows were')} already on the list and not added twice.")
        for change in item["renamed"]:
            lines.append(f"- The {change['what']} {change['old']} ({change['company']}) was already in use, so it was kept as {change['new']}.")
        lines.append("")
    for line in (moved_line(info), held_line(info)):
        if line:
            lines.append(line)
    lines.append("The demonstration files and the demonstration database were not changed.")
    return "\n".join(lines) + "\n"


def ensure(runs_dir: Path | None = None) -> bool:
    """Build the list when the added data sets and the last build disagree (a set added before the list existed,
    or a folder removed by hand), or when the list was built by an older version of the rules. Returns True when it built."""
    from calder_abm.db import is_current
    from dashboard.open_data import list_runs

    stamps = sorted(run["stamp"] for run in list_runs(runs_dir) if run["built"])
    info = manifest(runs_dir)
    built = sorted(item["stamp"] for item in info.get("sets") or [])
    if stamps == built and (not stamps or (is_current(book_db(runs_dir)) and not _date_is_due(info))):
        return False
    rebuild(runs_dir)
    return True


def _date_is_due(info: dict) -> bool:
    """True when the list was built for another last review date than its records and today's date give:
    a record that was dated in the future has reached its day, or the list was built before dates followed the data."""
    today = info.get("today")
    if today is None:
        return True
    cfg = load_all()
    dates, _said = review_dates(list(cfg["scenario"]["review_dates"]), list(today.get("days") or []), cfg)
    return dates[-1] != today.get("last")


def before_date(review: str) -> str:
    """The review date of the demonstration list that a comparison uses: this one, or, when the review date
    moved past the demonstration's last (today follows the data), the demonstration's last date."""
    dates = list(load_all()["scenario"]["review_dates"])
    earlier = [day for day in dates if day <= review]
    return earlier[-1] if earlier else review


def before_files(review: str) -> dict[str, dict]:
    """Each company's row on the demonstration list alone: what the list said before any file was added.
    On the demonstration's own review dates it is the same date; on a later one it is the demonstration's
    last date (before_date). Empty when the demonstration database is missing or was built by another version."""
    from calder_abm.db import connect, is_current
    from dashboard.queries import pipeline_rows

    path = demo_db()
    if not path.exists() or not is_current(path):
        return {}
    conn = connect(path)
    try:
        return {row["account_id"]: row for row in pipeline_rows(conn, before_date(review))}
    finally:
        conn.close()


def time_alone(info: dict, rows: list[dict], before: dict[str, dict]) -> list[dict]:
    """Companies that got no record from the added files and are different all the same, because the review
    date moved and time passed: [{"row", "before", "changed"}]. Empty when the date did not move.
    Both rows are the rules' own answers; nothing is judged here."""
    if not ((info or {}).get("today") or {}).get("moved"):
        return []
    fresh = info.get("fresh") or {}
    from_files = info.get("from_files") or {}
    out = []
    for row in rows:
        old = before.get(row["account_id"])
        if old is None or row["account_id"] in fresh or row["account_id"] in from_files:
            continue
        changed = [name for name in CHANGE_FIELDS if old.get(name) != row.get(name)]
        if changed:
            out.append({"row": row, "before": old, "changed": changed})
    return out


CHANGE_FIELDS = ("stage", "trend", "confidence", "attention", "title", "who")


def fresh_for(info: dict, rows: list[dict], review: str, before: dict[str, dict]) -> list[dict]:
    """What the added files hold for these companies on this review date, and what is different because of them.

    One item for each company in rows that got records from added files, in the order of rows:
    - "row": the company's row now, and "before": its row before any file was added (None for a new company);
    - "new": the company itself came from the files;
    - "labels": the data sets the records came from;
    - "counted": the records that had happened and arrived by this date, as [{"kind", "n", "newest"}];
    - "later": how many are dated or arrived after this date. They are stored, and not counted here;
    - "changed": which of stage, trend, confidence, attention, next step and person are different now.
    Nothing is judged here: both rows are the rules' own output. They are on the same date, unless the
    review date moved past the demonstration's last; then "before" is the demonstration on its last date.
    """
    fresh = info.get("fresh") or {}
    from_files = info.get("from_files") or {}
    out = []
    for row in rows:
        records = fresh.get(row["account_id"]) or []
        is_new = row["account_id"] in from_files
        if not records and not is_new:
            continue
        counted: dict[str, dict] = {}
        later = 0
        for record in records:
            happened = record.get("occurred_at") or ""
            arrived = record.get("received_at") or happened
            if not happened or happened > review or arrived > review:
                later += 1
                continue
            item = counted.setdefault(record["kind"], {"kind": record["kind"], "n": 0, "newest": ""})
            item["n"] += 1
            item["newest"] = max(item["newest"], happened)
        old = None if is_new else before.get(row["account_id"])
        labels = list(dict.fromkeys([record["label"] for record in records] + ([from_files[row["account_id"]]] if is_new else [])))
        out.append({
            "row": row,
            "before": old,
            "new": is_new,
            "labels": labels,
            "counted": sorted(counted.values(), key=lambda item: (-item["n"], item["kind"])),
            "later": later,
            "changed": [name for name in CHANGE_FIELDS if old is not None and old.get(name) != row.get(name)],
        })
    return out


def added_issues(runs_dir: Path | None = None) -> dict[str, int]:
    """How many more data problems of each kind the one list logged than the demonstration alone: the problems
    that came with the added files. Empty when no file is added or a database cannot be read."""
    if current_db(runs_dir) != book_db(runs_dir):
        return {}
    counts = []
    for path in (demo_db(), book_db(runs_dir)):
        try:
            conn = sqlite3.connect(path)
            try:
                counts.append(dict(conn.execute("SELECT issue_code, COUNT(*) FROM data_quality_issues GROUP BY issue_code").fetchall()))
            finally:
                conn.close()
        except sqlite3.Error:
            return {}
    before, now = counts
    return {code: n - before.get(code, 0) for code, n in now.items() if n > before.get(code, 0)}


def snapshot(runs_dir: Path | None = None) -> dict:
    """The list as it is: its last review date and each company's stage, attention and next step on it.
    Taken before and after a data set is removed, so the page can say what went back."""
    from calder_abm.db import connect
    from dashboard.queries import pipeline_rows, reviews

    conn = connect(current_db(runs_dir))
    try:
        dates = reviews(conn)
        last = dates[-1] if dates else ""
        rows = {row["account_id"]: {name: row[name] for name in ("account_name", "label", "attention", "title", "owner")} for row in pipeline_rows(conn, last)} if last else {}
    finally:
        conn.close()
    return {"last": last, "rows": rows}


def went_back(before: dict, after: dict) -> dict:
    """What is different on the list after a data set was removed: the review date, the companies that left,
    and each company whose stage, attention or next step is not what it was. Nothing is judged."""
    changed = []
    for key, old in before["rows"].items():
        new = after["rows"].get(key)
        if new is None:
            continue
        if any(old[name] != new[name] for name in ("label", "attention", "title")):
            changed.append({"name": new["account_name"], "was": old["label"], "now": new["label"], "step_was": old["title"], "step_now": new["title"]})
    gone = sorted(old["account_name"] for key, old in before["rows"].items() if key not in after["rows"])
    return {"last_was": before["last"], "last_now": after["last"], "changed": sorted(changed, key=lambda item: item["name"]), "gone": gone}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _names(names: list[str], limit: int = 8) -> str:
    if not names:
        return "none"
    shown = ", ".join(names[:limit])
    return shown + (f", and {len(names) - limit} more" if len(names) > limit else "")


def summary_line(runs_dir: Path | None = None) -> str:
    """One sentence for the sidebar: what the list that is showing holds."""
    info = manifest(runs_dir) if current_db(runs_dir) == book_db(runs_dir) else {}
    if not info:
        return "Showing the demonstration list."
    # the notes written on a company's page are a data set of their own; they are not files someone added
    notes_label = load_all()["write_back"]["data_set"]["label"]
    files = [item for item in info.get("sets") or [] if item["label"] != notes_label]
    written = sum(item.get("added_rows") or 0 for item in info.get("sets") or [] if item["label"] == notes_label)
    parts = []
    if files:
        added = len(info.get("from_files") or {})
        word = "data set" if len(files) == 1 else "data sets"
        parts.append(f"your files added ({len(files)} {word}, {added} new {'company' if added == 1 else 'companies'})")
    if written:
        parts.append(f"{written} {'note' if written == 1 else 'notes'} written here")
    if not parts:
        return "Showing the demonstration list."
    return f"Showing the demonstration list with {' and '.join(parts)}."
