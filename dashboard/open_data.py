"""Open a folder of supplied files from the dashboard, see what was read, then (only on request) read with AI.

Three steps, each one explicit:
1. Open data: the files (CSV exports or Excel workbooks) are copied to a run folder of their own and run through the intake, with the AI off.
   The run report says what was read, what was refused and what was left blank. Nothing is guessed.
2. Read with AI: shown only when a model has been chosen and its key is on this computer. It prints the
   cost first (an upper bound) and runs only after the person confirms. The AI reads the notes the phrase
   list missed and explains the playbook's next step; code checks every answer; the rules still decide.
3. The rows that were read are added to the one account list (dashboard/book.py): the demonstration list plus
   every data set added here, built once with the same rules. The demonstration data is never changed.

The demonstration folder itself is refused by the intake, as before.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from calder_abm.ai_mode import mode
from calder_abm.config_loader import load_all
from calder_abm.intake import IntakeError
from calder_abm.intake import run as run_intake
from calder_abm.paths import PROJECT, data_root

RUNS_DIR = PROJECT / "supplied"


def runs_root() -> Path:
    """Where added data sets live: supplied/ in the project, or beside the data when CALDER_DATA_DIR points
    elsewhere (the tests), so a test never reads or changes the files added on this computer."""
    if os.environ.get("CALDER_DATA_DIR"):
        return data_root() / "supplied"
    return RUNS_DIR


class OpenDataError(Exception):
    pass


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _safe_name(name: str) -> str:
    base = os.path.basename(name or "")
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip()
    return cleaned or "file.csv"


def save_uploads(files: list[tuple[str, bytes]], runs_dir: Path | None = None, label: str = "", by: str = "") -> Path:
    """Write the files to supplied/<stamp>/inbox and return that inbox folder. Each open gets its own run folder.
    by: the name of the person who added them, kept beside the files and shown on Open data."""
    if not files:
        raise OpenDataError("No files were chosen.")
    root = (runs_dir or runs_root()) / _stamp()
    while root.exists():  # two opens in the same second
        root = root.with_name(root.name + "b")
    inbox = root / "inbox"
    inbox.mkdir(parents=True)
    for name, data in files:
        (inbox / _safe_name(name)).write_bytes(data)
    (root / "label.txt").write_text(label or _label_from([inbox_name for inbox_name, _data in files]), encoding="utf-8")
    if by:
        (root / "added_by.txt").write_text(by, encoding="utf-8")
    return inbox


def _label_from(names: list[str]) -> str:
    """What uploaded files are called on the pages: their own names, the first two and how many more."""
    shown = [_safe_name(name) for name in names]
    if len(shown) <= 2:
        return " and ".join(shown)
    return f"{shown[0]}, {shown[1]} and {len(shown) - 2} more"


READ_SUFFIXES = (".csv", ".xlsx", ".xlsm")


def copy_folder(folder: Path, runs_dir: Path | None = None, by: str = "") -> Path:
    """Copy a folder's CSV files and Excel workbooks (not its subfolders) to a run folder of their own. The demonstration folder is refused first.

    Only CSV exports and Excel workbooks are copied. A file of another kind is listed by its name alone,
    with none of its content, so the report can still say it was not read. A folder with neither is
    refused before anything is copied.
    """
    from calder_abm.intake import _refuse_demo

    source = Path(folder).expanduser().resolve()
    if not source.is_dir():
        raise OpenDataError(f"The folder is not here: {source}")
    try:
        _refuse_demo(source)
    except IntakeError as exc:
        raise OpenDataError(str(exc)) from exc
    paths = [path for path in sorted(source.iterdir()) if path.is_file() and not path.name.startswith(".")]
    if not paths:
        raise OpenDataError(f"The folder {source} has no files in it.")
    if not any(path.suffix.lower() in READ_SUFFIXES for path in paths):
        raise OpenDataError(f"The folder {source} has no CSV files and no Excel workbooks in it. Nothing was copied.")
    files = [(path.name, path.read_bytes() if path.suffix.lower() in READ_SUFFIXES else b"") for path in paths]
    return save_uploads(files, runs_dir, label=source.name, by=by)


def discard_unbuilt(inbox: Path, runs_dir: Path | None = None) -> bool:
    """Remove the run folder of files that could not be read into a result, so nothing is left behind.

    Only a folder directly under supplied/ that has no built database is removed. Returns True when it was.
    """
    import shutil

    base = (runs_dir or runs_root()).resolve()
    root = Path(inbox).resolve().parent
    if root.parent != base or not root.is_dir() or root.name.startswith(("_", ".")):
        return False
    if (root / "out" / "calder_abm.db").exists():
        return False
    shutil.rmtree(root, ignore_errors=True)
    return not root.exists()


def list_runs(runs_dir: Path | None = None) -> list[dict]:
    """Every data set opened so far, newest first: its folder, label, and whether its database was built."""
    root = runs_dir or runs_root()
    if not root.exists():
        return []
    out = []
    for folder in sorted((f for f in root.iterdir() if f.is_dir() and not f.name.startswith(("_", "."))), reverse=True):
        db = folder / "out" / "calder_abm.db"
        files = sorted(f.name for f in (folder / "inbox").iterdir()) if (folder / "inbox").is_dir() else []
        out.append({
            "root": folder,
            "stamp": folder.name,
            "label": label_for(db),
            "db": db,
            "page": folder / "out" / "Calder-Hollis-Partner-View.html",
            "built": db.exists(),
            "files": files,
            "ai": (folder / "out" / "read_with_ai.txt").exists(),
            "by": _read_text(folder / "added_by.txt"),
            "added": _added_day(folder.name),
        })
    return out


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _added_day(stamp: str) -> str:
    """The day a data set was added, from its folder's name (20261116T091500Z), in this computer's time. Empty for any other name."""
    try:
        moment = datetime.strptime(stamp[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    return moment.astimezone().date().isoformat()


def delete_run(root: Path, runs_dir: Path | None = None) -> None:
    """Remove one opened data set: its copied files, database, page and report. Only folders under supplied/."""
    import shutil

    base = (runs_dir or runs_root()).resolve()
    target = Path(root).resolve()
    if target.parent != base or not target.is_dir() or target.name.startswith(("_", ".")):
        raise OpenDataError("Only a data set opened from this page can be deleted here. The demonstration data cannot be deleted.")
    shutil.rmtree(target)


def label_for(db_path: Path) -> str:
    """What the sidebar calls the data that is showing."""
    note = Path(db_path).parent.parent / "label.txt"
    try:
        return note.read_text(encoding="utf-8").strip() or Path(db_path).parent.parent.name
    except OSError:
        return Path(db_path).parent.parent.name


def open_folder(folder: Path, ai: bool = False) -> dict:
    """Run the intake on a folder. ai=True runs it in live mode (the caller has shown the cost and got a yes)."""
    folder = Path(folder).expanduser()
    out = folder.parent / "out"
    previous = os.environ.get("CALDER_AI")
    try:
        if ai:
            os.environ["CALDER_AI"] = "live"
        else:
            os.environ["CALDER_AI"] = "off"
        report = run_intake(folder, out, keep_rows=True)
    except IntakeError as exc:
        raise OpenDataError(str(exc)) from exc
    finally:
        if previous is None:
            os.environ.pop("CALDER_AI", None)
        else:
            os.environ["CALDER_AI"] = previous
    if ai:
        (out / "read_with_ai.txt").write_text("The notes in this data set were read with AI, and every answer was checked by code.\n", encoding="utf-8")
    return {
        "folder": folder,
        "out": out,
        "db": out / "calder_abm.db",
        "page": out / "Calder-Hollis-Partner-View.html",
        "report": report,
        "coverage": coverage(report),
        "ai": ai,
    }


def coverage(report: str) -> dict:
    """The run report, split into the parts a reader looks for first."""
    headings = {"Files", "Companies", "Missing", "Logged problems", "Result"}
    sections: dict[str, list[str]] = {"Header": []}
    current = "Header"
    for line in report.splitlines():
        if line.strip() in headings:
            current = line.strip()
            sections.setdefault(current, [])
        elif line.strip():
            sections.setdefault(current, []).append(line.strip())
    files = sections.get("Files", [])
    read = [l for l in files if ": read as " in l]
    refused = [l for l in files if "not read" in l or "not used" in l or "was not used" in l]
    rows_used = sum(int(m.group(1)) for l in files for m in [re.search(r"(\d+) rows? used", l)] if m)
    rows_not = sum(int(m.group(1)) for l in files for m in [re.search(r"(\d+) rows? not used", l)] if m)
    companies = next((int(m.group(1)) for l in sections.get("Companies", []) for m in [re.match(r"- (\d+) companies", l)] if m), 0)
    return {
        "files_read": len(read),
        "files_refused": len([l for l in files if "It was not read." in l]),
        "rows_used": rows_used,
        "rows_not_used": rows_not,
        "companies": companies,
        "missing": sections.get("Missing", []),
        "problems": sections.get("Logged problems", []),
        "files": files,
        "result": sections.get("Result", []),
    }


def ai_state(cfg: dict | None = None) -> dict:
    """Can the Read with AI button be offered? Never a key value, only whether one is set."""
    cfg = cfg or load_all()
    from calder_abm.ai_reader import _key_for

    model_id = (cfg["ai_reader"].get("reader_model") or "").strip()
    if not model_id:
        return {"ready": False, "model": "", "why": "No AI model has been chosen yet. The comparison in docs/ai-model-decision.md picks one; then reader_model is set in config/ai_reader.yaml."}
    try:
        has_key = bool(_key_for(model_id, cfg))
    except Exception:
        has_key = False
    if not has_key:
        from calder_abm.ai_reader import _model_settings

        key_name = _model_settings(cfg, model_id)["key_env"]
        return {"ready": False, "model": model_id, "why": f"The model is {model_id}, but {key_name} is not set on this computer. Put it in .env and start the dashboard again."}
    return {"ready": True, "model": model_id, "why": ""}


def ai_estimate(db_path: Path, cfg: dict | None = None) -> dict:
    """What a live read of this folder would send and cost, from the database the off run built."""
    from calder_abm.ai_spend import estimate, render
    from calder_abm.db import connect

    cfg = cfg or load_all()
    conn = connect(db_path)
    try:
        rows = estimate(conn, cfg, builds=1)
    finally:
        conn.close()
    return {"rows": rows, "text": render(rows, builds=1), "total": sum(r["cost"] for r in rows)}


def current_mode() -> str:
    return mode()
