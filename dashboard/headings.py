"""Ask AI how to read a table the rules do not know (config/headings.yaml).

The rules read a table by its headings. When a person adds a file whose headings the rules do not know, the page
says so before anything is added (calder_abm/intake.py, screen). The person may then ask the chosen model how to
read it. The model is sent only each table's headings and what each column's values look like, never a value, a
file name or a name of a company or a person. It answers with a choice and nothing else: which supported export the
table is, and which heading stands for which column. Code checks that choice here, and again when the file is read.
The person says yes or no; only a yes adds the file, with the headings they confirmed kept beside it.

Nothing is sent before the person presses the button that carries the cost. The key is never read here for anything
but the call, and never shown. Nothing here writes to the database, and no row is ever read by a model.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

from calder_abm import intake
from calder_abm.ai_adapters import AIReaderError, empty_usage, live_client, request_for
from calder_abm.ai_reader import (
    _add_usage,
    _key_for,
    _model_settings,
    _now,
    _parse_json,
    append_answer,
    call_model,
    estimate_cost,
    schema_sha256,
    sha256_text,
)
from calder_abm.config_loader import load_all
from calder_abm.paths import PROJECT, data_root

NONE = "none"
# A proposal the page sends back is sealed with a secret that lives only in this process, so the service can tell
# a proposal it checked from one that was changed on the way. Restarting the service forgets every seal.
_SECRET = secrets.token_bytes(32)

_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_OTHER_DATE = re.compile(r"^\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}$|^[A-Za-z]{3,9}\.? \d{1,2},? \d{4}$|^\d{1,2} [A-Za-z]{3,9}\.? \d{4}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_DOMAIN = re.compile(r"^(?:https?://)?(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:/\S*)?$")
_MONEY = re.compile(r"^(?:usd|us\$|\$|€|£)\s*[\d,]+(?:\.\d+)?\s*[kKmM]?$|^[\d,]+(?:\.\d+)?\s*[kKmM]$|^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
_YES_NO = {"yes", "no", "y", "n", "true", "false", "0", "1"}
# a web address standing where a heading should be; narrower than _DOMAIN, because headings such as Account.Name are common
_WEB = re.compile(r"^(?:https?://|www\.)\S+$|^(?:[A-Za-z0-9-]+\.)+(?:com|org|net|io|co|edu|gov|example)(?:/\S*)?$", re.IGNORECASE)


# ----------------------------------------------------------------------------- settings and state


def settings(cfg: dict | None = None) -> dict:
    return (cfg or load_all())["headings"]


def model_id(cfg: dict | None = None) -> str:
    cfg = cfg or load_all()
    return (cfg["headings"].get("headings_model") or cfg["ai_reader"].get("reader_model") or "").strip()


def answers_path() -> Path:
    """Where passed answers are kept. Beside the data when CALDER_DATA_DIR points elsewhere (the tests)."""
    if os.environ.get("CALDER_DATA_DIR"):
        return data_root() / "ai_answers" / "headings.jsonl"
    return PROJECT / settings()["answers_file"]


def state(cfg: dict | None = None) -> dict:
    """Can the model be asked from this computer? Never a key value: only whether one is set."""
    from dashboard import ask

    found = ask.state(cfg)
    return {"ready": found["ready"], "model": model_id(cfg) or found["model"], "why": found["why"]}


def kinds(cfg: dict | None = None) -> dict:
    """The exports a table can be read as: {export: {"label", "what", "columns": {column: {"label", "what",
    "needed"}}}}. Only an export the intake reads by its headings, and only columns it has."""
    cfg = cfg or load_all()
    mappings = cfg["source_mappings"]
    essential = (mappings.get("intake") or {}).get("essential") or {}
    out = {}
    for name, conf in (cfg["headings"].get("kinds") or {}).items():
        spec = mappings["files"].get(name)
        if spec is None or name not in essential:
            continue
        needed = {column for column in spec["columns"] if column in essential[name] or spec["columns"][column] in essential[name]}
        columns = {
            column: {"label": words["label"], "what": words["what"], "needed": column in needed}
            for column, words in (conf.get("columns") or {}).items()
            if column in spec["columns"]
        }
        out[name] = {"label": intake._label(name), "what": conf.get("what") or "", "columns": columns}
    return out


# ----------------------------------------------------------------------------- what is sent


def looks(values: list) -> str:
    """What a column's values look like, in words. No value is in the answer."""
    filled = [str(value).strip() for value in values if str(value or "").strip()]
    if not filled:
        return "empty"

    def most(test) -> bool:
        return sum(1 for value in filled if test(value)) >= 0.8 * len(filled)

    if most(_ISO_DAY.match):
        return "dates written YYYY-MM-DD"
    if most(_ISO_TIME.match):
        return "dates with a time of day"
    if most(_OTHER_DATE.match):
        return "dates in another form"
    if most(lambda value: bool(_ISO_DAY.match(value) or _ISO_TIME.match(value) or _OTHER_DATE.match(value))):
        return "dates, written in more than one form"
    if most(_EMAIL.match):
        return "email addresses"
    if most(lambda value: value.lower() in _YES_NO):
        return "yes or no"
    if most(_NUMBER.match):
        return "numbers"
    if most(_MONEY.match):
        return "amounts of money"
    if most(lambda value: " " not in value and bool(_DOMAIN.match(value))):
        return "web addresses"
    if sum(len(value) for value in filled) / len(filled) > 45:
        return "sentences"
    different = len({value.lower() for value in filled})
    if different == len(filled) and len(filled) > 1:
        return "short text, different in every row"
    return f"short text, {different} different {'value' if different == 1 else 'values'} in {len(filled)} {'row' if len(filled) == 1 else 'rows'}"


def like_a_value(heading) -> bool:
    """Is this "heading" a value: a date, a number, an amount, an email or web address, or a long sentence?"""
    text = str(heading or "").strip()
    return bool(
        len(text) > 60
        or _ISO_DAY.match(text)
        or _ISO_TIME.match(text)
        or _OTHER_DATE.match(text)
        or _EMAIL.match(text)
        or _NUMBER.match(text)
        or _MONEY.match(text)
        or _WEB.match(text)
    )


def first_row_is_data(table: dict) -> bool:
    """A table with no heading row: its first row, which the tool takes for headings, holds a value. Such a table
    is never put to the model, because its "headings" are somebody's data."""
    return any(like_a_value(heading) for heading in table.get("headings") or [])


def needs_help(table: dict) -> bool:
    """A table the model can be asked about: one the rules did not read, or read with headings they did not use.
    Only a table with headings; a file that is not a table at all (an older Excel format) is not, and neither is
    one whose first row is data."""
    return bool(
        table.get("table") and table.get("headings") and not table.get("confirmed") and not first_row_is_data(table) and (not table.get("kind") or table.get("unused"))
    )


def asked(tables: list[dict], cfg: dict | None = None) -> list[dict]:
    """The tables that would be sent, in order: at most max_tables, none with more than max_headings headings."""
    conf = settings(cfg)
    found = [table for table in tables if needs_help(table) and len(table["headings"]) <= int(conf.get("max_headings") or 40)]
    return found[: int(conf.get("max_tables") or 6)]


def packet(tables: list[dict], cfg: dict | None = None) -> dict:
    """What is sent for these tables: for each, its number, how the rules read it, and its headings with what each
    column's values look like. Never a value, never a file or sheet name."""
    known = kinds(cfg)
    out = []
    for number, table in enumerate(tables, start=1):
        rows = []
        if table.get("source") is not None:
            try:
                rows = table["source"].read()[1]
            except Exception:  # noqa: BLE001  (a table that cannot be read again is sent with its headings alone)
                rows = []
        read_as = f"read as {known[table['kind']]['label']}, with headings it did not use" if table.get("kind") in known else "not recognised"
        out.append(
            {
                "table": number,
                "rows": len(rows),
                "rules": read_as,
                "columns": [{"heading": heading, "looks": looks([row.get(heading) for row in rows])} for heading in table["headings"]],
            }
        )
    return {"tables": out}


def body_text(sent: dict, cfg: dict | None = None) -> str:
    """The message the model gets after the instructions: the kinds it may choose from, then the tables."""
    lines = ["KINDS"]
    for name, kind in kinds(cfg).items():
        lines.append(f'kind "{name}" ({kind["label"]}): {kind["what"]}')
        for column, words in kind["columns"].items():
            lines.append(f'  column "{column}"{" (needed)" if words["needed"] else ""}: {words["what"]}')
    lines.append("")
    for table in sent["tables"]:
        lines.append(f'TABLE {table["table"]} ({table["rows"]} rows; the tool\'s own rules: {table["rules"]})')
        for column in table["columns"]:
            lines.append(f'  heading {json.dumps(column["heading"], ensure_ascii=False)}: {column["looks"]}')
        lines.append("")
    return "\n".join(lines).strip()


def digest(sent: dict) -> str:
    return sha256_text(json.dumps(sent, sort_keys=True, ensure_ascii=False))


def answer_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["tables"],
        "properties": {
            "tables": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["table", "kind", "columns"],
                    "properties": {
                        "table": {"type": "integer"},
                        "kind": {"type": "string"},
                        "columns": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["heading", "column"],
                                "properties": {"heading": {"type": "string"}, "column": {"type": "string"}},
                            },
                        },
                    },
                },
            }
        },
    }


def estimate(tables: list[dict], cfg: dict | None = None) -> dict:
    """What asking about these tables sends and costs at most: every try the settings allow."""
    cfg = cfg or load_all()
    conf = settings(cfg)
    chosen = asked(tables, cfg)
    body = body_text(packet(chosen, cfg), cfg) if chosen else ""
    tries = 1 + int(conf.get("retries") or 0)
    usage = {"input": (int((len(conf["instructions"]) + len(body)) / 4) + 300) * tries, "output": int(conf["max_output_tokens"]) * tries}
    model = model_id(cfg)
    try:
        prices = _model_settings(cfg, model)["price_per_million"] if model else {}
    except AIReaderError:
        prices = {}
    return {"model": model, "tables": len(chosen), "calls": tries, "cost": estimate_cost(usage, prices) if chosen else 0.0}


# ----------------------------------------------------------------------------- the check


def check(parsed, chosen: list[dict], cfg: dict | None = None) -> dict:
    """Is the model's answer a choice the tool can use? Returns {"problems": [...], "proposals": {table name:
    {"kind", "columns": [[heading, column], ...]}}, "none": [names the model said are none of the exports],
    "same": [names the rules already read as that export, where the model adds no heading]}.
    A proposal is kept only when the same check the intake makes says it fits the table."""
    cfg = cfg or load_all()
    known = kinds(cfg)
    mappings = cfg["source_mappings"]
    rules, files = mappings.get("intake") or {}, mappings["files"]
    problems: list[str] = []
    proposals: dict[str, dict] = {}
    none: list[str] = []
    same: list[str] = []
    if not isinstance(parsed, dict) or not isinstance(parsed.get("tables"), list):
        return {"problems": ["the answer is not a list of tables"], "proposals": {}, "none": [], "same": []}
    seen: set[int] = set()
    for item in parsed["tables"]:
        if not isinstance(item, dict) or not isinstance(item.get("table"), int) or isinstance(item.get("table"), bool):
            problems.append("a table in the answer has no number")
            continue
        number = item["table"]
        if number < 1 or number > len(chosen):
            problems.append(f"table {number} was not asked about")
            continue
        if number in seen:
            problems.append(f"table {number} is answered twice")
            continue
        seen.add(number)
        table = chosen[number - 1]
        kind = item.get("kind")
        if kind == NONE:
            none.append(table["name"])
            continue
        if kind not in known:
            problems.append(f"table {number}: {kind!r} is not one of the kinds")
            continue
        pairs = item.get("columns")
        if not isinstance(pairs, list) or not all(isinstance(pair, dict) and isinstance(pair.get("heading"), str) and isinstance(pair.get("column"), str) for pair in pairs):
            problems.append(f"table {number}: the columns are not pairs of a heading and a column")
            continue
        if not pairs and table.get("kind") == kind:
            same.append(table["name"])  # the rules already read it as this export, and the model adds no heading
            continue
        offered = [pair["column"] for pair in pairs if pair["column"] not in known[kind]["columns"]]
        if offered:
            problems.append(f"table {number}: {', '.join(sorted(set(offered)))} is not a column of {kind}")
            continue
        given = {"kind": kind, "columns": [[pair["heading"], pair["column"]] for pair in pairs]}
        problem = intake.headings_problem(table["headings"], given, rules, files)
        if problem:
            problems.append(f"table {number}: {problem}")
            continue
        proposals[table["name"]] = given
    for number in range(1, len(chosen) + 1):
        if number not in seen:
            problems.append(f"table {number} has no answer")
    if problems:  # an answer with anything wrong in it is not used at all
        return {"problems": problems, "proposals": {}, "none": [], "same": []}
    return {"problems": problems, "proposals": proposals, "none": none, "same": same}


# ----------------------------------------------------------------------------- saved answers


def load_saved(path: Path, model: str, prompt_version: str) -> dict[str, dict]:
    found: dict[str, dict] = {}
    if not path.exists():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("model") == model and row.get("prompt_version") == prompt_version:
            found[row.get("request_sha256") or ""] = row
    return found


def saved_rows(path: Path | None = None) -> dict[str, dict]:
    """Every saved answer for the chosen model: the ones that come with the tool, then this computer's own."""
    cfg = load_all()
    model, version = model_id(cfg), settings(cfg)["prompt_version"]
    if not model:
        return {}
    repository = PROJECT / settings(cfg)["answers_file"]
    found = load_saved(repository, model, version)
    own = path or answers_path()
    if own != repository:
        found.update(load_saved(own, model, version))
    return found


# ----------------------------------------------------------------------------- asking


def propose(tables: list[dict], allow_live: bool = False, sender=None, path: Path | None = None, sleeper=time.sleep) -> dict:
    """Ask how to read the tables the rules did not know.

    allow_live: the person pressed the button that carried the cost. Without it only a saved answer is used.
    sender(body) -> (text, usage, finish) stands in for the model in tests.

    Returns {"status": "proposed" | "failed" | "unavailable" | "nothing", "proposals": {table name: {...}},
    "none": [...], "saved", "calls", "cost", "model", "why"}. Only an answer that passed the check is saved.
    """
    cfg = load_all()
    conf = settings(cfg)
    model = model_id(cfg)
    out = {"status": "unavailable", "proposals": {}, "none": [], "same": [], "saved": False, "calls": 0, "cost": 0.0, "model": model, "why": "", "problems": []}
    chosen = asked(tables, cfg)
    if not chosen:
        out.update({"status": "nothing", "why": "No table needs it."})
        return out
    sent = packet(chosen, cfg)
    key = digest(sent)
    path = path or answers_path()
    row = saved_rows(path).get(key) if model else None
    if row is not None:
        parsed, bad = _parse_json(row.get("raw_text") or "")
        checked = {"problems": ["the saved answer is not valid JSON"], "proposals": {}, "none": [], "same": []} if bad else check(parsed, chosen, cfg)
        out.update({"saved": True, "status": "failed" if checked["problems"] else "proposed", "proposals": checked["proposals"], "none": checked["none"], "same": checked["same"], "problems": checked["problems"]})
        return out
    if not allow_live:
        out["why"] = "No saved answer fits these headings."
        return out
    if not model:
        out["why"] = "No AI model has been chosen."
        return out
    if sender is None and not _key_for(model, cfg):
        out["why"] = f"The key for {model} is not on this computer."
        return out
    base = body_text(sent, cfg)
    body = base
    total = empty_usage()
    client = None
    text, finish = "", ""
    checked: dict = {"problems": ["no answer"], "proposals": {}, "none": [], "same": []}
    tries = 1 + int(conf.get("retries") or 0)
    try:
        for attempt in range(tries):
            if sender is None:
                if client is None:
                    client = live_client(model, _key_for(model, cfg))
                payload = request_for(model, conf["instructions"].strip(), body, answer_schema(), int(conf["max_output_tokens"]), _model_settings(cfg, model).get("reasoning") or {})
                text, usage, finish = call_model(model, payload, client, sleeper)
            else:
                text, usage, finish = sender(body)
            out["calls"] += 1
            _add_usage(total, usage)
            parsed, bad = _parse_json(text or "")
            checked = {"problems": ["the answer is not valid JSON"], "proposals": {}, "none": [], "same": []} if bad else check(parsed, chosen, cfg)
            if not checked["problems"]:
                break
            if attempt + 1 < tries:
                body = base + "\n\nYour last answer was not accepted: " + "; ".join(checked["problems"][:5]) + ". Answer again and fix this."
    except Exception as exc:  # noqa: BLE001 (no internet, a refused call, a missing package: say which kind, never the message)
        out["cost"] = estimate_cost(total, _prices(cfg, model))
        out["why"] = f"The AI could not be reached ({type(exc).__name__}). Nothing was read."
        return out
    out["cost"] = estimate_cost(total, _prices(cfg, model))
    out["problems"] = checked["problems"]
    if checked["problems"]:
        out["status"] = "failed"
        return out
    append_answer(path, {
        "request_sha256": key,
        "model": model,
        "prompt_version": conf["prompt_version"],
        "schema_sha256": schema_sha256(answer_schema()),
        "raw_text": text,
        "finish_reason": finish,
        "usage": total,
        "created_at": _now(),
    })
    out.update({"status": "proposed", "proposals": checked["proposals"], "none": checked["none"], "same": checked["same"]})
    return out


def _prices(cfg: dict, model: str) -> dict:
    try:
        return _model_settings(cfg, model)["price_per_million"]
    except AIReaderError:
        return {}


# ----------------------------------------------------------------------------- the seal


def seal(name: str, headings: list[str], given: dict) -> str:
    """A mark on one proposal that this process checked: the table's name, its headings and the choice."""
    text = json.dumps({"name": name, "headings": list(headings), "kind": given.get("kind"), "columns": given.get("columns")}, sort_keys=True, ensure_ascii=False)
    return hmac.new(_SECRET, text.encode("utf-8"), hashlib.sha256).hexdigest()


def sealed(name: str, headings: list[str], given: dict, mark: str) -> bool:
    return isinstance(mark, str) and hmac.compare_digest(seal(name, headings, given), mark)
