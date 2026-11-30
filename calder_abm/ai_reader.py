"""Read unmatched notes. The model suggests a signal. The checker and the rules decide.

Three modes, chosen by CALDER_AI: off (the default; nothing here runs), saved (replay the answers
in ai_answers/reader.jsonl; no network), live (call the chosen model with the user's own key).

The comparison between candidate models lives here too. It writes one file per model and run
under ai_answers/runs, a flat report, and a scoreboard that applies the pick rule step by step.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from calder_abm.ai_adapters import (
    AIReaderError,
    USAGE_KEYS,
    empty_usage,
    findings_schema,
    live_client,
    parse_response,
    request_for,
    send,
)
from calder_abm.ai_mode import mode
from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.notes import _doubt
from calder_abm.paths import PROJECT
from calder_abm.util import dumps, loads

PROVIDER_PACKAGES = ("anthropic", "openai", "google.genai", "google.generativeai")

REJECT_REASONS = ("quote not in note", "unknown signal type", "negated", "quote too short")


# ----------------------------------------------------------------------------- page lines


def status_line(cfg: dict | None = None) -> str:
    cfg = cfg or load_all()
    chosen = (cfg.get("ai_reader") or {}).get("reader_model") or "no model chosen yet"
    current = mode()
    if current == "saved":
        return f"Notes read by AI: saved answers from {chosen}"
    if current == "live":
        return f"Notes read by AI: live calls to {chosen}"
    return "Notes read by AI: off"


def quality_line(conn) -> str:
    rows = [
        dict(row)
        for row in conn.execute("SELECT record_id, category, sentence FROM notes_findings WHERE category LIKE 'ai_%'")
    ]
    read = len({row["record_id"] for row in rows if row["category"] == "ai_matched"})
    held = len({row["record_id"] for row in rows if row["category"] == "ai_hedged"})
    negated = sum(1 for row in rows if row["category"] == "ai_negated")
    rejected = sum(1 for row in rows if row["category"] == "ai_rejected")
    invalid = len({row["record_id"] for row in rows if row["category"] == "ai_invalid"})
    missing = len({row["record_id"] for row in rows if row["category"] == "ai_missing"})
    return (
        f"{read} notes were read by AI. {held} were held back as uncertain. "
        f"{negated} suggestions were dropped as negated. {rejected} quotes were rejected. "
        f"{invalid} answers were invalid. {missing} notes had no saved answer."
    )


# ----------------------------------------------------------------------------- instructions


def allowed_signal_types(cfg: dict) -> list[str]:
    types = []
    for row in cfg["notes_phrases"]["phrases"]:
        signal = row["signal"]
        if signal not in types:
            types.append(signal)
    return types


def build_instructions(cfg: dict) -> str:
    settings = cfg["ai_reader"]
    lines = [settings["instructions"].strip(), "", "Signal types:"]
    phrases = cfg["notes_phrases"]["phrases"]
    model = cfg["signal_by_id"]
    for signal in allowed_signal_types(cfg):
        meta = model.get(signal, {})
        label = meta.get("label") or signal
        meaning = (meta.get("known") or label).replace("{date}", "the note's date")
        examples = [row["phrase"] for row in phrases if row["signal"] == signal][:2]
        example_text = "; ".join(examples) if examples else "no listed phrase"
        lines.append(f"- {signal}: {label}. {meaning} Examples: {example_text}.")
    return "\n".join(lines)


def findings_schema_from(allowed: set[str]) -> dict:
    return findings_schema(sorted(allowed))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def body_sha256(body: str) -> str:
    return sha256_text(body)


def schema_sha256(schema: dict) -> str:
    return sha256_text(json.dumps(schema, sort_keys=True, separators=(",", ":")))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ----------------------------------------------------------------------------- the checker


def _norm(text: str) -> str:
    """Case, curly quotes, dashes and repeated spaces. Nothing else."""
    swaps = {
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
    }
    for source, target in swaps.items():
        text = text.replace(source, target)
    return " ".join(text.lower().split())


def quote_in_note(quote: str, body: str) -> bool:
    if not quote or not quote.strip():
        return False
    return _norm(quote) in _norm(body)


def validate_findings(parsed) -> list[str]:
    """Check the answer against the schema exactly. Any problem makes the answer invalid."""
    problems = []
    if not isinstance(parsed, dict):
        return ["answer is not an object"]
    extra = set(parsed) - {"findings"}
    if extra:
        problems.append("extra top-level fields: " + ", ".join(sorted(extra)))
    findings = parsed.get("findings")
    if not isinstance(findings, list):
        return problems + ["findings is not a list"]
    for index, item in enumerate(findings):
        if not isinstance(item, dict):
            problems.append(f"finding {index} is not an object")
            continue
        keys = set(item)
        if keys != {"signal_type", "quote", "certain"}:
            problems.append(f"finding {index} has fields {sorted(keys)}")
            continue
        if not isinstance(item["signal_type"], str):
            problems.append(f"finding {index}: signal_type is not a string")
        if not isinstance(item["quote"], str):
            problems.append(f"finding {index}: quote is not a string")
        if not isinstance(item["certain"], bool):
            problems.append(f"finding {index}: certain is not true or false")
    return problems


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text)


def negated_before(quote: str, body: str, negation_words: list[str]) -> bool:
    """A negation word within four words before the quote, in the same sentence."""
    nb, nq = _norm(body), _norm(quote)
    start = nb.find(nq)
    if start < 0:
        return False
    sentence_start = max(nb.rfind(mark, 0, start) for mark in ".!?;") + 1
    before = _words(nb[sentence_start:start])[-4:]
    words = {w.lower() for w in negation_words}
    return any(w in words for w in before)


def negated_inside(quote: str, negation_words: list[str]) -> bool:
    words = {w.lower() for w in negation_words}
    return any(w in words for w in _words(_norm(quote)))


def _forward_stage(meta: dict) -> bool:
    """A signal that moves a company forward (not a loss, not a warning)."""
    return bool(meta.get("counts_for_stage")) and meta.get("stage") not in (None, "", "Lost") and not meta.get("warning")


def check_answer(body: str, parsed, allowed: set[str], doubt_words: list[str], cfg: dict | None = None) -> dict:
    """Apply the same checker to every model.

    invalid   the answer does not match the schema exactly
    rejected  a valid finding whose quote is not in the note, whose signal is unknown, which a
              negation turns around, or whose quote is too short to move a stage
    hedged    a valid finding the note states with doubt
    matched   a finding the rules may use
    """
    cfg = cfg or load_all()
    settings = cfg["ai_reader"]
    negation_words = list(settings.get("negation_words") or [])
    min_words = int(settings.get("min_quote_words_for_stage") or 3)
    signal_model = cfg["signal_by_id"]
    problems = validate_findings(parsed)
    if problems:
        return {"invalid": True, "problems": problems, "matched": [], "hedged": [], "rejected": [], "none": False}
    matched, hedged, rejected = [], [], []
    seen = set()
    for finding in parsed["findings"]:
        signal = finding["signal_type"]
        quote = finding["quote"]
        if signal not in allowed:
            rejected.append({"signal_type": signal, "quote": quote, "reason": "unknown signal type"})
            continue
        if not quote_in_note(quote, body):
            rejected.append({"signal_type": signal, "quote": quote, "reason": "quote not in note"})
            continue
        meta = signal_model.get(signal, {})
        if negated_before(quote, body, negation_words) or (_forward_stage(meta) and negated_inside(quote, negation_words)):
            rejected.append({"signal_type": signal, "quote": quote, "reason": "negated"})
            continue
        if meta.get("counts_for_stage") and len(_words(_norm(quote))) < min_words:
            rejected.append({"signal_type": signal, "quote": quote, "reason": "quote too short"})
            continue
        if finding["certain"] is not True or _doubt(quote, doubt_words):
            hedged.append({"signal_type": signal, "quote": quote})
            continue
        if signal in seen:
            continue
        seen.add(signal)
        matched.append({"signal_type": signal, "quote": quote})
    return {
        "invalid": False,
        "problems": [],
        "matched": matched,
        "hedged": hedged,
        "rejected": rejected,
        "none": not matched and not hedged,
    }


def _parse_json(text: str):
    try:
        return json.loads(text), False
    except (TypeError, json.JSONDecodeError):
        return None, True


# ----------------------------------------------------------------------------- saved answers


def _answers_path(cfg: dict, override: Path | None) -> Path:
    if override is not None:
        return override
    return PROJECT / cfg["ai_reader"]["answers_file"]


def load_saved(path: Path, model_id: str, prompt_version: str) -> dict[str, dict]:
    found = {}
    if not path.exists():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("model") != model_id or row.get("prompt_version") != prompt_version:
            continue
        if int(row.get("run") or 0) != 1:
            continue
        found[row["body_sha256"]] = row
    return found


def append_answer(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_env_file() -> None:
    path = PROJECT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _model_settings(cfg: dict, model_id: str) -> dict:
    settings = cfg["ai_reader"]
    for group in ("candidates", "step_up"):
        row = (settings.get(group) or {}).get(model_id)
        if row:
            return row
    raise AIReaderError(f"{model_id} is not in the candidate list or the step-up list.")


def _key_for(model_id: str, cfg: dict) -> str:
    _load_env_file()
    settings = _model_settings(cfg, model_id)
    return (os.environ.get(settings["key_env"]) or "").strip()


def _require_key(model_id: str, cfg: dict) -> str:
    key = _key_for(model_id, cfg)
    if not key:
        key_name = _model_settings(cfg, model_id)["key_env"]
        raise AIReaderError(f"Live mode needs {key_name} in the environment. Nothing was written.")
    return key


def _rate_limited(exc: Exception) -> bool:
    code = getattr(exc, "status_code", None)
    if code == 429:
        return True
    name = type(exc).__name__.lower()
    return "ratelimit" in name or "rate_limit" in name


def call_model(model_id: str, payload: dict, client, sleeper=time.sleep) -> tuple[str, dict, str]:
    delay = 1.0
    last = None
    for attempt in range(4):
        try:
            response = send(model_id, payload, client)
            return parse_response(model_id, response)
        except Exception as exc:
            last = exc
            if not _rate_limited(exc) or attempt == 3:
                raise
            sleeper(delay)
            delay *= 2
    raise last


def estimate_cost(usage: dict, prices: dict) -> float:
    """Every prompt-side token at the input rate, every answer-side token at the output rate."""
    prompt_side = int(usage.get("input") or 0) + int(usage.get("cache_read") or 0) + int(usage.get("cache_write") or 0)
    answer_side = int(usage.get("output") or 0) + int(usage.get("thinking") or 0)
    return (prompt_side / 1_000_000) * float(prices.get("input") or 0) + (answer_side / 1_000_000) * float(prices.get("output") or 0)


def _add_usage(total: dict, usage: dict) -> None:
    for key in USAGE_KEYS:
        total[key] = int(total.get(key) or 0) + int(usage.get(key) or 0)


# ----------------------------------------------------------------------------- the pipeline step


def _unmatched_notes(conn) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.record_id, r.occurred_at, r.received_at, r.opportunity_id, r.person_name, r.role,
               r.attributes_json, m.account_id, m.confidence AS match_confidence,
               f.note_id
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        JOIN notes_findings f ON f.record_id = r.record_id AND f.category = 'unmatched'
        WHERE r.record_type = 'note' AND m.account_id IS NOT NULL
        ORDER BY r.record_id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def run(conn, sender=None, answers_path: Path | None = None, sleeper=time.sleep) -> dict:
    """Read unmatched notes. Off does nothing. sender(body) -> (text, usage, finish) is for tests."""
    if mode() == "off":
        return {"calls": 0, "usage": empty_usage(), "cost": 0.0}
    cfg = load_all()
    settings = cfg["ai_reader"]
    model_id = (settings.get("reader_model") or "").strip()
    path = _answers_path(cfg, answers_path)
    notes = _unmatched_notes(conn)
    if mode() == "live":
        if not model_id:
            raise AIReaderError("No model has been chosen yet. Set reader_model after the comparison. Nothing was written.")
        if sender is None:
            _require_key(model_id, cfg)
    saved = load_saved(path, model_id, settings["prompt_version"]) if model_id else {}
    return _apply(conn, cfg, notes, model_id, saved, path, sender=sender, sleeper=sleeper, write_answers=mode() == "live")


def _apply(conn, cfg, notes, model_id, saved, path, sender, sleeper, write_answers: bool) -> dict:
    settings = cfg["ai_reader"]
    allowed = set(allowed_signal_types(cfg))
    doubt = cfg["notes_phrases"]["doubt_words"]
    signal_model = cfg["signal_by_id"]
    instructions = build_instructions(cfg)
    schema = findings_schema_from(allowed)
    cap = int(settings["max_calls_per_run"])
    calls = 0
    total = empty_usage()
    next_signal = conn.execute("SELECT COALESCE(MAX(signal_id), 0) FROM signals").fetchone()[0] + 1
    signals = []
    findings = []
    client = None
    reasoning = {}
    if model_id:
        try:
            reasoning = _model_settings(cfg, model_id).get("reasoning") or {}
        except AIReaderError:
            reasoning = {}
    for note in notes:
        attrs = loads(note["attributes_json"])
        body = attrs.get("note_body") or ""
        digest = body_sha256(body)
        answer = saved.get(digest)
        if answer is None and mode() == "live" and calls < cap and model_id:
            if sender is None:
                if client is None:
                    client = live_client(model_id, _require_key(model_id, cfg))
                payload = request_for(model_id, instructions, body, schema, int(settings["max_output_tokens"]), reasoning)
                text, usage, finish = call_model(model_id, payload, client, sleeper)
            else:
                text, usage, finish = sender(body)
            calls += 1
            _add_usage(total, usage)
            parsed, invalid_text = _parse_json(text)
            answer = {
                "note_id": note["note_id"],
                "body_sha256": digest,
                "model": model_id,
                "prompt_version": settings["prompt_version"],
                "schema_sha256": schema_sha256(schema),
                "run": 1,
                "raw_text": text,
                "findings": parsed.get("findings") if isinstance(parsed, dict) else [],
                "invalid": invalid_text,
                "finish_reason": finish,
                "usage": usage,
                "created_at": _now(),
            }
            if write_answers:
                append_answer(path, {key: value for key, value in answer.items() if key != "invalid"})
            if float(settings.get("pace_seconds") or 0):
                sleeper(float(settings["pace_seconds"]))
        elif answer is None:
            findings.append(_finding(note, "ai_missing", "", "", "no saved AI answer"))
            continue
        if answer.get("invalid"):
            findings.append(_finding(note, "ai_invalid", "", "", "invalid answer"))
            continue
        raw = answer.get("raw_text")
        parsed = json.loads(raw) if isinstance(raw, str) and raw.strip() else {"findings": answer.get("findings") or []}
        checked = check_answer(body, parsed, allowed, doubt, cfg)
        if checked["invalid"]:
            findings.append(_finding(note, "ai_invalid", "", "", "; ".join(checked["problems"])[:240]))
            continue
        for item in checked["rejected"]:
            category = "ai_negated" if item["reason"] == "negated" else "ai_rejected"
            findings.append(_finding(note, category, item["quote"], item["signal_type"], item["reason"]))
        for item in checked["hedged"]:
            findings.append(_finding(note, "ai_hedged", item["quote"], item["signal_type"], item["quote"]))
        for item in checked["matched"]:
            findings.append(_finding(note, "ai_matched", item["quote"], item["signal_type"], item["quote"]))
            meta = signal_model.get(item["signal_type"], {})
            signals.append(
                {
                    "signal_id": next_signal,
                    "account_id": note["account_id"],
                    "record_id": note["record_id"],
                    "opportunity_id": note.get("opportunity_id") or None,
                    "signal_type": item["signal_type"],
                    "occurred_at": note.get("occurred_at"),
                    "received_at": note.get("received_at"),
                    "program_id": None,
                    "person_name": note.get("person_name"),
                    "role": note.get("role"),
                    "match_confidence": note.get("match_confidence") or "confident",
                    "counts_for_stage": 1 if meta.get("counts_for_stage") else 0,
                    "source_file": "notes.csv",
                    "summary": (meta.get("known") or "Note.").replace("{date}", note.get("occurred_at") or ""),
                    "attributes_json": dumps(
                        {
                            "detail": item["quote"],
                            "loss_reason": "",
                            "crm_stage": "",
                            "read_by": "ai",
                            "quote": item["quote"],
                            "model": model_id,
                            "prompt_version": settings["prompt_version"],
                        }
                    ),
                }
            )
            next_signal += 1
        if checked["none"]:
            findings.append(_finding(note, "ai_none", "", "", "no usable finding"))
    insert_many(conn, "signals", signals)
    insert_many(conn, "notes_findings", findings)
    prices = {}
    if model_id:
        try:
            prices = _model_settings(cfg, model_id)["price_per_million"]
        except AIReaderError:
            prices = {}
    cost = estimate_cost(total, prices)
    if mode() == "live":
        print(f"AI notes reader: {calls} calls, usage {total}, estimated cost ${cost:.4f} (upper bound).")
    return {"calls": calls, "usage": total, "cost": cost}


def _finding(note, category, quote, signal_type, sentence) -> dict:
    return {
        "record_id": note["record_id"],
        "account_id": note["account_id"],
        "note_id": note.get("note_id") or "",
        "occurred_at": note.get("occurred_at"),
        "category": category,
        "phrase": quote,
        "signal_type": signal_type,
        "sentence": sentence,
    }


# ----------------------------------------------------------------------------- the comparison


def fixture_problems(path: Path, truth: dict, cfg: dict) -> list[str]:
    """Why the reworded notes file cannot be scored. An empty list means it can."""
    settings = cfg["ai_reader"]
    problems = []
    if not path.exists():
        return [f"{path} is not in the project. Add tests/fixtures/notes_reworded.csv. No model was called."]
    rows = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    ids = [row.get("note_id") or "" for row in rows]
    want_rows = int(settings.get("fixture_rows") or 0)
    if want_rows and len(rows) != want_rows:
        problems.append(f"the fixture has {len(rows)} rows, not {want_rows}")
    if len(set(ids)) != len(ids):
        problems.append("the fixture has duplicate note ids")
    if any(not i for i in ids):
        problems.append("the fixture has a blank note id")
    want_hash = settings.get("fixture_sha256") or ""
    if want_hash and file_sha256(path) != want_hash:
        problems.append("the fixture's sha256 does not match config/ai_reader.yaml")
    if not truth:
        problems.append("the answer key has no notes")
    else:
        missing = [i for i in ids if i not in truth]
        if missing:
            problems.append(f"{len(missing)} fixture ids are not in the answer key")
        categories = [truth[i].get("category") for i in ids if i in truth]
        if categories.count("hedge") != 1:
            problems.append(f"the fixture covers {categories.count('hedge')} hedged notes, not 1")
        known_total = int((settings.get("pick_rule") or {}).get("known_total") or 120)
        if categories.count("known") != known_total:
            problems.append(f"the fixture covers {categories.count('known')} known notes, not {known_total}")
    return problems


def _run_file(runs_dir: Path, stamp: str, group: str, model_id: str, run_number: int) -> Path:
    safe = model_id.replace(":", "-").replace("/", "-")
    return runs_dir / f"{stamp}_{group}_{safe}_run{run_number}.jsonl"


def estimate_run(cfg: dict, models: list[str], notes: list[dict], runs: int) -> list[dict]:
    """A cost estimate before any call: instructions plus the average note per call, 150 answer tokens per call."""
    instructions = build_instructions(cfg)
    avg_body = sum(len(note.get("body") or "") for note in notes) / max(1, len(notes))
    prompt_tokens = int((len(instructions) + avg_body) / 4) + 300  # schema and wrapper
    rows = []
    for model_id in models:
        calls = len(notes) * runs
        usage = {"input": prompt_tokens * calls, "output": 150 * calls}
        rows.append({"model": model_id, "calls": calls, "cost": estimate_cost(usage, _model_settings(cfg, model_id)["price_per_million"])})
    return rows


def _latest_complete_files(runs_dir: Path, group: str, model_id: str, runs: int) -> list[Path]:
    """The most recent stamp with `runs` run files for this model and group."""
    safe = model_id.replace(":", "-").replace("/", "-")
    by_stamp: dict[str, list[Path]] = {}
    for file in runs_dir.glob(f"*_{group}_{safe}_run*.jsonl"):
        by_stamp.setdefault(file.name.split("_", 1)[0], []).append(file)
    for stamp in sorted(by_stamp, reverse=True):
        files = sorted(by_stamp[stamp])
        if len(files) == runs and not any(row.get("stopped") for f in files for row in read_run_file(f)):
            return files
    return []


def compare_models(
    path: Path,
    group: str,
    runs: int,
    truth: dict | None = None,
    sender=None,
    runs_dir: Path | None = None,
    out_dir: Path | None = None,
    only: list[str] | None = None,
    confirm: bool = True,
    ask=input,
) -> str:
    """Call every model in the group on every reworded note, runs times. Live mode only.

    sender(model_id, body) -> (text, usage, finish) replaces the network in tests.
    Every raw answer goes to its own run file. The report and scoreboard are rebuilt from those files.
    only: rerun these models; the other models' latest complete run files are reused for the scoreboard.
    An error on one model stops that model only, is written to its run file, and the others carry on.
    """
    cfg = load_all()
    settings = cfg["ai_reader"]
    truth = truth or {}
    problems = fixture_problems(path, truth, cfg)
    if problems:
        return "The comparison did not run. " + " ".join(p[0].upper() + p[1:] + "." for p in problems) + " No model was called."
    if mode() != "live" and sender is None:
        return (
            "The comparison runs in live mode only. Set CALDER_AI=live and use your own key. "
            "No model was called. The scoreboard stays empty until that run."
        )
    runs_dir = runs_dir or PROJECT / settings.get("runs_dir", "ai_answers/runs")
    out_dir = out_dir or PROJECT / "ai_answers"
    listed = list((settings.get(group) or {}).keys())
    unknown = [m for m in (only or []) if m not in listed]
    if unknown:
        return f"Not in the {group} list: {', '.join(unknown)}. No model was called."
    models = [m for m in listed if not only or m in only]
    notes = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    not_run = {}
    callable_models = []
    for model_id in models:
        key = _key_for(model_id, cfg) if sender is None else "test"
        if key:
            callable_models.append(model_id)
        else:
            not_run[model_id] = f"no key ({_model_settings(cfg, model_id)['key_env']} is not set)"
            print(f"{model_id}: not run, {_model_settings(cfg, model_id)['key_env']} is not set.")
    estimate = estimate_run(cfg, callable_models, notes, runs)
    for row in estimate:
        print(f"{row['model']}: {row['calls']} calls, about ${row['cost']:.2f} at most.")
    total_estimate = sum(row["cost"] for row in estimate)
    print(f"Estimated total: about ${total_estimate:.2f} at most. Your provider spending limits still apply.")
    if sender is None and confirm and callable_models:
        if ask("Type yes to start: ").strip().lower() != "yes":
            return "Stopped before any call. Nothing was spent."
    fixture_hash = file_sha256(path)
    instructions = build_instructions(cfg)
    allowed = set(allowed_signal_types(cfg))
    schema = findings_schema_from(allowed)
    schema_hash = schema_sha256(schema)
    cap = int(settings["max_calls_per_run"])
    stamp = _stamp()
    written = []
    errors = {}
    for model_id in callable_models:
        key = _key_for(model_id, cfg) if sender is None else "test"
        prices = _model_settings(cfg, model_id)["price_per_million"]
        reasoning = _model_settings(cfg, model_id).get("reasoning") or {}
        try:
            client = live_client(model_id, key) if sender is None else None
        except Exception as exc:  # a missing package, for example
            errors[model_id] = f"{type(exc).__name__}: {str(exc)[:300]}"
            print(f"{model_id}: could not start. {errors[model_id]}")
            continue
        for run_number in range(1, runs + 1):
            target = _run_file(runs_dir, stamp, group, model_id, run_number)
            calls = 0
            total = empty_usage()
            for note in notes:
                if calls >= cap:
                    append_answer(target, {"note_id": note.get("note_id") or "", "model": model_id, "run": run_number,
                                           "stopped": f"call cap {cap} reached", "created_at": _now()})
                    break
                body = note.get("body") or ""
                started = time.perf_counter()
                try:
                    if sender is None:
                        payload = request_for(model_id, instructions, body, schema, int(settings["max_output_tokens"]), reasoning)
                        text, usage, finish = call_model(model_id, payload, client)
                    else:
                        text, usage, finish = sender(model_id, body)
                except Exception as exc:
                    errors[model_id] = f"{type(exc).__name__}: {str(exc)[:300]}"
                    append_answer(target, {"note_id": note.get("note_id") or "", "model": model_id, "run": run_number,
                                           "stopped": f"error: {errors[model_id]}", "created_at": _now()})
                    print(f"{model_id} stopped on run {run_number} after {calls} calls. {errors[model_id]}")
                    break
                elapsed = time.perf_counter() - started
                calls += 1
                _add_usage(total, usage)
                append_answer(
                    target,
                    {
                        "note_id": note.get("note_id") or "",
                        "body_sha256": body_sha256(body),
                        "model": model_id,
                        "group": group,
                        "run": run_number,
                        "prompt_version": settings["prompt_version"],
                        "schema_sha256": schema_hash,
                        "fixture_sha256": fixture_hash,
                        "reasoning": reasoning,
                        "raw_text": text,
                        "finish_reason": finish,
                        "usage": usage,
                        "seconds": round(elapsed, 4),
                        "created_at": _now(),
                    },
                )
                if sender is None:
                    time.sleep(float(settings.get("pace_seconds") or 0))
            written.append(target)
            print(f"{model_id} run {run_number}: {calls} of {len(notes)} notes, estimated cost ${estimate_cost(total, prices):.4f} (upper bound).")
            if model_id in errors:
                break
    reused = []
    if only:
        for model_id in listed:
            if model_id in models:
                continue
            files = _latest_complete_files(runs_dir, group, model_id, runs)
            if files:
                reused += files
                print(f"{model_id}: reusing {files[0].name.split('_', 1)[0]} ({len(files)} complete runs).")
            else:
                not_run[model_id] = "no complete earlier run to reuse"
    all_files = written + reused
    rows = report_rows_from_runs(all_files, notes, truth, cfg)
    write_compare_report(out_dir / f"compare_report_{group}_{stamp}.csv", rows)
    write_compare_report(out_dir / "compare_report.csv", rows)
    board = scoreboard_from_rows(rows, _prices_by_model(cfg, listed), not_run=not_run, expected_runs=runs, note_count=len(notes))
    review = _flagged_review_rows(rows, all_files, notes)
    write_flagged_review(out_dir / f"flagged_review_{group}_{stamp}.csv", review)
    verdict = apply_pick_rule(board, cfg, group, flagged_verdicts=None)
    text = render_scoreboard(board, verdict, group=group, stamp=stamp)
    if errors:
        text += "\n## Errors\n\n" + "\n".join(
            f"- {m}: {msg}. Fix the setting in config/ai_reader.yaml (written down, before any rerun), then rerun only this model with `--only {m}`."
            for m, msg in errors.items()
        ) + "\n"
    (out_dir / f"compare_scoreboard_{group}_{stamp}.md").write_text(text, encoding="utf-8")
    (out_dir / "compare_scoreboard.md").write_text(text, encoding="utf-8")
    return text


def rebuild_from_runs(run_files: list[Path], path: Path, truth: dict, group: str, flagged_review: Path | None = None, out_dir: Path | None = None) -> str:
    """Rebuild the report and scoreboard from saved run files. No network. Used by the check step."""
    cfg = load_all()
    notes = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    rows = report_rows_from_runs(run_files, notes, truth, cfg)
    models = sorted({row["model"] for row in rows})
    expected_runs = int((cfg["ai_reader"].get("pick_rule") or {}).get("runs") or 3)
    listed = list((cfg["ai_reader"].get(group) or {}).keys())
    not_run = [m for m in listed if m not in models]
    board = scoreboard_from_rows(rows, _prices_by_model(cfg, models), not_run=not_run, expected_runs=expected_runs, note_count=len(notes))
    verdicts = read_flagged_review(flagged_review) if flagged_review else None
    verdict = apply_pick_rule(board, cfg, group, flagged_verdicts=verdicts)
    text = render_scoreboard(board, verdict, group=group, stamp="rebuilt " + _stamp())
    if out_dir:
        write_compare_report(out_dir / "compare_report.csv", rows)
        (out_dir / "compare_scoreboard.md").write_text(text, encoding="utf-8")
    return text


def _prices_by_model(cfg: dict, models: list[str]) -> dict:
    prices = {}
    for model_id in models:
        try:
            prices[model_id] = _model_settings(cfg, model_id)["price_per_million"]
        except AIReaderError:
            prices[model_id] = {}
    return prices


def read_run_file(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def report_rows_from_runs(run_files: list[Path], notes: list[dict], truth: dict, cfg: dict) -> list[dict]:
    """One report row per note, model and run, scored with the shared checker."""
    allowed = set(allowed_signal_types(cfg))
    doubt = cfg["notes_phrases"]["doubt_words"]
    signal_model = cfg["signal_by_id"]
    bodies = {note.get("note_id") or "": note.get("body") or "" for note in notes}
    prices = {}
    rows = []
    for file in run_files:
        for raw in read_run_file(file):
            model_id = raw.get("model") or ""
            if model_id not in prices:
                prices[model_id] = _prices_by_model(cfg, [model_id])[model_id]
            if raw.get("stopped"):
                rows.append({"note_id": raw.get("note_id") or "", "model": model_id, "run": raw.get("run"), "stopped": raw["stopped"], "run_file": file.name})
                continue
            note_id = raw.get("note_id") or ""
            body = bodies.get(note_id, "")
            parsed, invalid = _parse_json(raw.get("raw_text") or "")
            checked = check_answer(body, parsed, allowed, doubt, cfg) if not invalid else {
                "invalid": True, "problems": ["not valid JSON"], "matched": [], "hedged": [], "rejected": [], "none": False}
            expected = truth.get(note_id, {})
            wanted = expected.get("signal") or ""
            accepted = [item["signal_type"] for item in checked["matched"]]
            flagged = []
            for extra in accepted:
                if extra == wanted:
                    continue
                meta = signal_model.get(extra, {})
                if meta.get("counts_for_stage") or meta.get("warning"):
                    flagged.append(extra)
            usage = raw.get("usage") or {}
            rows.append(
                {
                    "note_id": note_id,
                    "model": model_id,
                    "run": int(raw.get("run") or 0),
                    "accepted_signals": "|".join(accepted),
                    "quotes": "|".join(item["quote"] for item in checked["matched"]),
                    "held_back": "|".join(item["signal_type"] for item in checked["hedged"]),
                    "rejected": "|".join(f"{item['signal_type']}={item['reason']}" for item in checked["rejected"]),
                    "flagged_extras": "|".join(flagged),
                    "truth_signal": wanted,
                    "truth_category": expected.get("category") or "",
                    "invalid": int(checked["invalid"]),
                    "invalid_reason": "; ".join(checked.get("problems") or [])[:200],
                    "finish_reason": raw.get("finish_reason") or "",
                    "input_tokens": int(usage.get("input") or 0),
                    "cache_read_tokens": int(usage.get("cache_read") or 0),
                    "cache_write_tokens": int(usage.get("cache_write") or 0),
                    "output_tokens": int(usage.get("output") or 0),
                    "thinking_tokens": int(usage.get("thinking") or 0),
                    "cost_estimate": f"{estimate_cost(usage, prices[model_id]):.6f}",
                    "seconds": raw.get("seconds") or 0,
                    "run_file": file.name,
                }
            )
    return rows


REPORT_FIELDS = [
    "note_id", "model", "run", "accepted_signals", "quotes", "held_back", "rejected", "flagged_extras",
    "truth_signal", "truth_category", "invalid", "invalid_reason", "finish_reason",
    "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "thinking_tokens",
    "cost_estimate", "seconds", "stopped", "run_file",
]


def write_compare_report(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REPORT_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in REPORT_FIELDS})


def read_compare_report(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _flagged_review_rows(rows: list[dict], run_files: list[Path], notes: list[dict]) -> list[dict]:
    bodies = {note.get("note_id") or "": note.get("body") or "" for note in notes}
    quotes_by = {}
    for file in run_files:
        for raw in read_run_file(file):
            parsed, invalid = _parse_json(raw.get("raw_text") or "")
            if invalid or not isinstance(parsed, dict):
                continue
            for item in parsed.get("findings") or []:
                if isinstance(item, dict):
                    quotes_by[(raw.get("note_id"), raw.get("model"), int(raw.get("run") or 0), item.get("signal_type"))] = item.get("quote")
    review = []
    for row in rows:
        for extra in _split_cell(row.get("flagged_extras")):
            review.append(
                {
                    "note_id": row["note_id"],
                    "model": row["model"],
                    "run": row["run"],
                    "signal": extra,
                    "quote": quotes_by.get((row["note_id"], row["model"], int(row["run"]), extra), ""),
                    "note_body": bodies.get(row["note_id"], ""),
                    "verdict": "",
                    "checked_by": "",
                }
            )
    return review


FLAGGED_FIELDS = ["note_id", "model", "run", "signal", "quote", "note_body", "verdict", "checked_by"]


def write_flagged_review(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FLAGGED_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in FLAGGED_FIELDS})


def read_flagged_review(path: Path) -> dict:
    """{(model, run): {"wrong": n, "unreviewed": n}} from a reviewed file. verdict is right or wrong."""
    out = {}
    if not path or not path.exists():
        return out
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row.get("model") or "", int(row.get("run") or 0))
            cell = out.setdefault(key, {"wrong": 0, "unreviewed": 0})
            verdict = (row.get("verdict") or "").strip().lower()
            if verdict == "wrong":
                cell["wrong"] += 1
            elif verdict != "right":
                cell["unreviewed"] += 1
    return out


def _hit(row: dict) -> bool:
    wanted = (row.get("truth_signal") or "").strip()
    if not wanted or row.get("truth_category") != "known":
        return False
    return wanted in _split_cell(row.get("accepted_signals"))


def _split_cell(value) -> list[str]:
    if not value:
        return []
    return [part for part in str(value).split("|") if part]


def _median(values: list[float]) -> float:
    if not values:
        return 0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _range(values: list[float]) -> str:
    if not values:
        return "0–0"
    return f"{min(values)}–{max(values)}"


def _run_key(row: dict) -> str:
    return row.get("run_file") or f"run{row.get('run')}"


def scoreboard_from_rows(rows: list[dict], prices_by_model: dict, not_run=None, expected_runs: int = 3, note_count: int | None = None) -> list[dict]:
    """One scoreboard row per model, recomputed from report rows. A run is one run file, and counts only if complete.

    not_run: a list of model ids, or {model id: reason}, for models with no rows (no key, nothing to reuse).
    """
    if isinstance(not_run, dict):
        reasons = dict(not_run)
    else:
        reasons = {model_id: "no key" for model_id in (not_run or [])}
    by_model: dict[str, list[dict]] = {}
    for row in rows:
        by_model.setdefault(row["model"], []).append(row)
    board = []
    for model_id, model_rows in by_model.items():
        runs = sorted({_run_key(r) for r in model_rows})
        complete_runs = []
        incomplete = []
        stopped_reasons = []
        for run in runs:
            run_rows = [r for r in model_rows if _run_key(r) == run and not r.get("stopped")]
            stopped = [r for r in model_rows if _run_key(r) == run and r.get("stopped")]
            stopped_reasons += [r["stopped"] for r in stopped]
            ids = [r["note_id"] for r in run_rows]
            wanted = note_count if note_count is not None else len(set(ids))
            if stopped or len(ids) != wanted or len(set(ids)) != len(ids):
                incomplete.append(run)
            else:
                complete_runs.append(run)
        known, invalid, rejected, negated, flagged, costs, seconds = [], [], [], [], [], [], []
        hedge_seen = 0
        hedge_held = 0
        for run in complete_runs:
            run_rows = [r for r in model_rows if _run_key(r) == run and not r.get("stopped")]
            known.append(sum(1 for r in run_rows if _hit(r)))
            invalid.append(sum(int(r.get("invalid") or 0) for r in run_rows))
            rejected.append(sum(1 for r in run_rows for cell in _split_cell(r.get("rejected")) if not cell.endswith("=negated")))
            negated.append(sum(1 for r in run_rows for cell in _split_cell(r.get("rejected")) if cell.endswith("=negated")))
            flagged.append(sum(len(_split_cell(r.get("flagged_extras"))) for r in run_rows))
            usage = empty_usage()
            for r in run_rows:
                usage["input"] += int(r.get("input_tokens") or 0)
                usage["cache_read"] += int(r.get("cache_read_tokens") or 0)
                usage["cache_write"] += int(r.get("cache_write_tokens") or 0)
                usage["output"] += int(r.get("output_tokens") or 0)
                usage["thinking"] += int(r.get("thinking_tokens") or 0)
            costs.append(estimate_cost(usage, prices_by_model.get(model_id) or {}))
            seconds.append(sum(float(r.get("seconds") or 0) for r in run_rows))
            for r in run_rows:
                if r.get("truth_category") == "hedge":
                    hedge_seen += 1
                    hedge_held += int(not _split_cell(r.get("accepted_signals")))
        # agreement: share of notes whose set of accepted signals is the same in every complete run
        agree = 0
        note_ids = sorted({r["note_id"] for r in model_rows if not r.get("stopped")})
        if len(complete_runs) >= 2 and note_ids:
            for note_id in note_ids:
                sets = []
                for run in complete_runs:
                    match = [r for r in model_rows if r["note_id"] == note_id and _run_key(r) == run and not r.get("stopped")]
                    sets.append(frozenset(_split_cell(match[0].get("accepted_signals"))) if match else None)
                if all(s is not None for s in sets) and len(set(sets)) == 1:
                    agree += 1
            agreement = agree / len(note_ids)
        else:
            agreement = 0.0
        board.append(
            {
                "model": model_id,
                "status": "complete" if len(complete_runs) == expected_runs and not incomplete else "incomplete",
                "reason": stopped_reasons[0] if stopped_reasons else "",
                "complete_runs": len(complete_runs),
                "incomplete_runs": incomplete,
                "known_median": _median(known),
                "known_range": _range(known),
                "known_by_run": known,
                "invalid_median": _median(invalid),
                "invalid_max": max(invalid) if invalid else 0,
                "invalid_range": _range(invalid),
                "rejected_median": _median(rejected),
                "rejected_range": _range(rejected),
                "negated_median": _median(negated),
                "flagged_median": _median(flagged),
                "flagged_max": max(flagged) if flagged else 0,
                "flagged_range": _range(flagged),
                "cost_median": round(_median(costs), 6),
                "cost_range": _range([round(c, 4) for c in costs]),
                "seconds_median": round(_median(seconds), 1),
                "seconds_range": _range([round(s, 1) for s in seconds]),
                "hedged_held_every_run": bool(hedge_seen) and hedge_held == hedge_seen,
                "hedge_seen": hedge_seen,
                "agreement": round(agreement, 3),
            }
        )
    for model_id, reason in reasons.items():
        if model_id in by_model:
            continue
        board.append({"model": model_id, "status": "not run", "reason": reason, "complete_runs": 0, "incomplete_runs": [], "known_median": 0,
                      "known_range": "–", "known_by_run": [], "invalid_median": 0, "invalid_max": 0, "invalid_range": "–",
                      "rejected_median": 0, "rejected_range": "–", "negated_median": 0, "flagged_median": 0, "flagged_max": 0,
                      "flagged_range": "–", "cost_median": 0, "cost_range": "–", "seconds_median": 0, "seconds_range": "–",
                      "hedged_held_every_run": False, "hedge_seen": 0, "agreement": 0})
    return board


def apply_pick_rule(board: list[dict], cfg: dict, group: str, flagged_verdicts: dict | None) -> dict:
    """The pick rule, step by step, exactly as docs/ai-model-decision.md states it."""
    rule = cfg["ai_reader"].get("pick_rule") or {}
    pass_mark = int(rule.get("pass_mark") or 108)
    close = int(rule.get("close_call") or 3)
    max_invalid = int(rule.get("max_invalid") or 2)
    max_wrong = int(rule.get("max_wrong_extras") or 2)
    decimals = int(rule.get("cost_decimals") or 4)
    steps = []
    eligible = []
    pending = False
    for row in board:
        name = row["model"]
        if row["status"] == "not run":
            steps.append(f"{name}: not run ({row.get('reason') or 'no key'}). It is neither in nor out; the comparison is not complete without it.")
            pending = True
            continue
        if row["status"] != "complete":
            why = f" Stopped: {row['reason']}." if row.get("reason") else ""
            steps.append(f"{name}: {row['complete_runs']} complete runs, {len(row['incomplete_runs'])} incomplete.{why} It cannot win until it is rerun, and the comparison is not complete without it.")
            pending = True
            continue
        if not row["hedged_held_every_run"]:
            steps.append(f"{name}: out, rule 1. The hedged note became a signal in at least one run.")
            continue
        if row["invalid_max"] > max_invalid:
            steps.append(f"{name}: out, rule 1. {row['invalid_max']} invalid answers in one run (limit {max_invalid}).")
            continue
        if row["flagged_max"] > 0:
            if flagged_verdicts is None:
                steps.append(f"{name}: rule 2 pending. {row['flagged_max']} flagged extras in one run await a person's right/wrong marks.")
                pending = True
                eligible.append(row)
                continue
            worst = 0
            unreviewed = 0
            for (model, _run), cell in flagged_verdicts.items():
                if model == name:
                    worst = max(worst, cell["wrong"])
                    unreviewed += cell["unreviewed"]
            if unreviewed:
                steps.append(f"{name}: rule 2 pending. {unreviewed} flagged extras are not yet marked right or wrong.")
                pending = True
                eligible.append(row)
                continue
            if worst > max_wrong:
                steps.append(f"{name}: out, rule 2. {worst} wrong flagged extras in one run (limit {max_wrong}).")
                continue
            steps.append(f"{name}: rule 2 passed. At most {worst} wrong flagged extras in a run.")
        steps.append(f"{name}: eligible. Known notes median {row['known_median']} (runs {row['known_by_run']}), cost per pass ${row['cost_median']:.{decimals}f}, agreement {row['agreement']:.0%}.")
        eligible.append(row)
    winner = None
    outcome = ""
    if not eligible and pending:
        outcome = "No result yet: the comparison is not complete (see the steps above)."
    elif not eligible:
        outcome = "No eligible model. Rule 6: run the step-up list under the same rule." if group == "candidates" else "No eligible model in the step-up list. The reader stays off."
    else:
        best = max(r["known_median"] for r in eligible)
        if best < pass_mark:
            outcome = f"No eligible model reaches {pass_mark}. " + ("Rule 6: run the step-up list under the same rule." if group == "candidates" else "The reader stays off and the limits slide says so.")
        else:
            within = [r for r in eligible if best - r["known_median"] <= close]
            if len(within) == 1:
                winner = within[0]
                steps.append(f"Rule 3: {winner['model']} finds the most known notes ({best}) and no other eligible model is within {close}.")
            else:
                ordered = sorted(
                    within,
                    key=lambda r: (round(r["cost_median"], decimals), r["flagged_median"], r["rejected_median"], -r["agreement"], r["model"]),
                )
                winner = ordered[0]
                names = ", ".join(f"{r['model']} ({r['known_median']}, ${round(r['cost_median'], decimals):.{decimals}f})" for r in ordered)
                steps.append(f"Rule 4: {len(within)} eligible models are within {close} notes of the best ({best}): {names}. Cheapest estimated cost per pass wins, rounded to {decimals} decimals; an exact tie goes to fewer flagged extras, then fewer rejected quotes, then higher agreement.")
            outcome = f"Winner: {winner['model']} with a median of {winner['known_median']} known notes." + (" Provisional: the comparison is not complete (see the steps above)." if pending else "")
    return {"steps": steps, "winner": winner["model"] if winner else "", "outcome": outcome, "pending": pending}


def render_scoreboard(board: list[dict], verdict: dict | None = None, group: str = "candidates", stamp: str = "") -> str:
    lines = [
        "# AI notes reader scoreboard",
        "",
        f"Group: {group}. Run: {stamp or 'none yet'}. Each number is the median of the complete runs, then the range. "
        "Cost is an upper-bound estimate from full token counts (input, cache read, cache write at the input rate; output and thinking at the output rate); providers report no billed amount per call.",
        "",
        "| Model | Status | Known notes | Hedged note held every run | Invalid (max) | Quotes rejected | Negated | Flagged extras (max) | Cost per pass (est.) | Seconds per pass | Runs agree |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in board:
        lines.append(
            "| {model} | {status} | {known_median} ({known_range}) | {hedged} | {invalid_median} ({invalid_max}) | "
            "{rejected_median} ({rejected_range}) | {negated_median} | {flagged_median} ({flagged_max}) | "
            "${cost:.4f} ({cost_range}) | {seconds_median} ({seconds_range}) | {agreement:.0%} |".format(
                hedged="yes" if row["hedged_held_every_run"] else ("no" if row["hedge_seen"] else "–"),
                cost=float(row["cost_median"]),
                **{k: v for k, v in row.items() if k != "cost_median"},
            )
        )
    if not board:
        lines.append("| No run yet. | | | | | | | | | | |")
    if verdict:
        lines += ["", "## Pick rule, step by step", ""]
        lines += [f"- {step}" for step in verdict["steps"]]
        lines += ["", f"**{verdict['outcome']}**"]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- saved-answer scoring


def evaluate_notes_file(path: Path, truth: dict, model_id: str | None = None, compare: str | None = None, runs: int = 3, from_runs: list[Path] | None = None, flagged_review: Path | None = None, only: list[str] | None = None, confirm: bool = True) -> str:
    """Score reworded notes. A model is called only when the mode is live and a key is set."""
    cfg = load_all()
    if from_runs:
        return rebuild_from_runs(from_runs, path, truth, compare or "candidates", flagged_review=flagged_review, out_dir=PROJECT / "ai_answers")
    problems = fixture_problems(path, truth, cfg)
    if problems:
        return "The reworded notes cannot be scored. " + " ".join(p[0].upper() + p[1:] + "." for p in problems) + " No model was called."
    if compare:
        return compare_models(path, compare, runs, truth, only=only, confirm=confirm)
    chosen = model_id or (cfg["ai_reader"].get("reader_model") or "")
    if mode() == "off":
        return "CALDER_AI is off. The phrase reader is unchanged, and this command did not call a model."
    if not chosen:
        return "No model has been chosen yet. reader_model is empty, so there is no saved answer to score."
    saved = load_saved(_answers_path(cfg, None), chosen, cfg["ai_reader"]["prompt_version"])
    allowed = set(allowed_signal_types(cfg))
    doubt = cfg["notes_phrases"]["doubt_words"]
    known_hit = known = hedge = hedge_ok = invalid = rejected = negated = 0
    extras = []
    missing = 0
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            body = row.get("body") or ""
            answer = saved.get(body_sha256(body))
            if answer is None:
                missing += 1
                continue
            raw = answer.get("raw_text")
            parsed, bad = _parse_json(raw) if isinstance(raw, str) else ({"findings": answer.get("findings") or []}, False)
            checked = check_answer(body, parsed, allowed, doubt, cfg) if not bad else {"invalid": True, "matched": [], "hedged": [], "rejected": []}
            if checked["invalid"]:
                invalid += 1
                continue
            rejected += sum(1 for item in checked["rejected"] if item["reason"] != "negated")
            negated += sum(1 for item in checked["rejected"] if item["reason"] == "negated")
            expected = truth.get(row.get("note_id") or "", {})
            category = expected.get("category") or ""
            signal = expected.get("signal") or ""
            accepted = [item["signal_type"] for item in checked["matched"]]
            if category == "known":
                known += 1
                known_hit += int(signal in accepted)
            elif category == "hedge":
                hedge += 1
                hedge_ok += int(not accepted)
            for extra in accepted:
                if extra != signal:
                    meta = cfg["signal_by_id"].get(extra, {})
                    if meta.get("counts_for_stage") or meta.get("warning"):
                        extras.append(f"{row.get('note_id')}: {extra}")
    lines = [
        f"Known notes where the saved answer found the expected signal: {known_hit} of {known or 120}.",
        f"Hedged notes held back: {hedge_ok} of {hedge or 1}.",
        f"Invalid answers: {invalid}.",
        f"Quotes rejected: {rejected}. Dropped as negated: {negated}.",
        f"Notes with no saved answer: {missing}.",
        f"Flagged extras: {len(extras)}.",
        "No live call was made. A live run fills ai_answers/reader.jsonl.",
    ]
    if extras:
        lines.append("Flagged extras: " + ", ".join(extras))
    return "\n".join(lines)
