"""Read an Excel workbook (.xlsx or .xlsm) as tables of text, one table for each worksheet.

Nothing is worked out. A cell is read as the value Excel saved in the file. A date cell becomes its day
as YYYY-MM-DD (with its time of day when it has one), a whole number loses its ".0", and a blank stays
blank. Macros are never run. Whatever could not be read is said in a line for the run report: a hidden
sheet, a cell that holds an Excel error, a formula that has no saved result, a column with no heading.
"""

from __future__ import annotations

import datetime as dt
import math
import zipfile
from pathlib import Path

SUFFIXES = (".xlsx", ".xlsm")
OLD_SUFFIXES = (".xls", ".xlsb")


class WorkbookError(Exception):
    """The workbook cannot be read. The message is one line for the run report."""


def cell_text(value) -> str:
    """One cell as the text a CSV export of the same sheet would hold."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, dt.datetime):
        if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
            return value.date().isoformat()
        return value.replace(microsecond=0).isoformat(sep=" ")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return str(value)


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def read(path: Path, max_unpacked_mb: int = 200) -> list[dict]:
    """Every worksheet, in the workbook's order.

    Each item: {"sheet": its name, "fieldnames": [...], "rows": [{heading: text}], "said": [...],
    "skip": "" or why there is nothing to read on it}. The headings are the first row that is not empty.
    """
    try:
        import openpyxl
    except ImportError as exc:
        raise WorkbookError(
            "Excel workbooks need the openpyxl package. Run pip install -r requirements.txt and add the file again. It was not read."
        ) from exc
    try:
        with zipfile.ZipFile(path) as packed:
            unpacked = sum(item.file_size for item in packed.infolist())
    except (zipfile.BadZipFile, OSError) as exc:
        raise WorkbookError("the workbook could not be opened. It may be protected with a password, or damaged. It was not read.") from exc
    if unpacked > max_unpacked_mb * 1024 * 1024:
        raise WorkbookError(
            f"the workbook is larger than {max_unpacked_mb} MB when unpacked. Save the sheets you need as CSV and add those. It was not read."
        )
    try:
        values = openpyxl.load_workbook(path, read_only=True, data_only=True)
        formulas = openpyxl.load_workbook(path, read_only=True, data_only=False)
    except Exception as exc:  # openpyxl raises many kinds of error on a file it cannot read
        raise WorkbookError("the workbook could not be opened. It may be protected with a password, or damaged. It was not read.") from exc
    try:
        return [_sheet(sheet, formulas[sheet.title]) for sheet in values.worksheets]
    except WorkbookError:
        raise
    except Exception as exc:
        raise WorkbookError("the workbook could not be read to the end. It may be damaged. It was not read.") from exc
    finally:
        values.close()
        formulas.close()


def _grid(sheet) -> list[list]:
    # The used range written in the file can be wrong. Without it, every row that is there is read.
    sheet.reset_dimensions()
    return [list(row) for row in sheet.iter_rows()]


def _sheet(sheet, with_formulas) -> dict:
    out = {"sheet": sheet.title, "fieldnames": [], "rows": [], "said": [], "skip": ""}
    if sheet.sheet_state != "visible":
        out["skip"] = "the sheet is hidden. It was not read."
        return out
    grid = _grid(sheet)
    start = next((index for index, row in enumerate(grid) if any(cell_text(cell.value).strip() for cell in row)), None)
    if start is None:
        out["skip"] = "the sheet is empty. Nothing to read."
        return out
    head = [cell_text(cell.value).strip() for cell in grid[start]]
    named = [(index, name) for index, name in enumerate(head) if name]
    kept = {index for index, _name in named}
    out["fieldnames"] = [name for _index, name in named]
    # formulas that Excel never worked out: the file holds the formula and no result
    unsaved_at = set()
    for r, row in enumerate(_grid(with_formulas)):
        if r <= start:
            continue
        for c, cell in enumerate(row):
            if cell.data_type == "f" and c in kept:
                unsaved_at.add((r, c))
    errors = unsaved = 0
    stray: set[int] = set()
    for r, row in enumerate(grid):
        if r <= start:
            continue
        values = {}
        blank = True
        for c, cell in enumerate(row):
            if c not in kept:
                if cell_text(cell.value).strip():
                    stray.add(c)
                continue
            if cell.data_type == "e":
                errors += 1
                text = ""
            else:
                text = cell_text(cell.value)
                # An untyped cell with a formula and no value was never worked out. A formula whose saved
                # result is an empty text is typed, and is simply blank.
                if cell.value is None and cell.data_type == "n" and (r, c) in unsaved_at:
                    unsaved += 1
            if text.strip():
                blank = False
            values[head[c]] = text
        if blank:
            continue
        out["rows"].append({name: values.get(name, "") for name in out["fieldnames"]})
    if errors:
        out["said"].append(
            f"{_count(errors, 'cell holds', 'cells hold')} an Excel error such as #N/A. {'It was' if errors == 1 else 'They were'} read as blank."
        )
    if unsaved:
        out["said"].append(
            f"{_count(unsaved, 'cell holds', 'cells hold')} a formula with no saved result. {'It was' if unsaved == 1 else 'They were'} read as blank. "
            "Open the workbook in Excel, save it, and add it again."
        )
    if stray:
        out["said"].append(
            f"{_count(len(stray), 'column has', 'columns have')} values but no heading. {'It was' if len(stray) == 1 else 'They were'} not read."
        )
    return out
