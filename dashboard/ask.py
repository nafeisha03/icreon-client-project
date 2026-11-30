"""Ask about this company: a question typed on a company's page, answered from that company's record only.

The chosen model gets what the AI adviser gets (calder_abm/ai_adviser.py) and nothing more: the stage,
trend and confidence, the next step the rules chose with its reason, the records on file (an id, a date
and a rule-written one-line summary) and the open questions. Every company and person name is replaced
before anything is sent, in the record and in the question. The model never sees a note's own words.

The model explains. It never chooses a stage or a next step. Code checks every answer before it is shown:
- the stage and the step are the ones the rules chose, unchanged;
- every sentence names what it rests on (a record, an open question, the rules' reading, the chosen step),
  and every id it names is this company's on this review date;
- a date or an amount in a sentence is on a record or a question that same sentence cites;
- a date is written in a way that can be checked, and nothing is a forecast;
- no name and no unfilled {token} appears.
An answer that fails any check is not shown; the page says "I can't answer that from the record."

An answer that passed is saved (config/ask.yaml, answers_file). The same question on the same record is
then answered again from the saved answer: no call, no cost, no internet. The page labels it as saved.
A live call is made only when a model is chosen, its key is on this computer, and the person has ticked
the box that shows the cost. The key is never read here for anything but the call, and never shown.

Nothing here writes to the database. No stage, trend, confidence, attention or next step can change.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import time
from operator import itemgetter
from pathlib import Path

from calder_abm import ai_adviser
from calder_abm.ai_adapters import (
    AIReaderError,
    empty_usage,
    live_client,
    request_for,
    split_model,
)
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
from calder_abm.config_loader import display_stage, load_all
from calder_abm.paths import PROJECT, data_root
from calder_abm.trace import describe_records
from calder_abm.util import loads, long_date
from dashboard import access

STATE, STEP = "STATE", "STEP"
MONTHS = ai_adviser.MONTHS
ISO_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
LONG_RE = re.compile(rf"\b(?:{MONTHS}) \d{{1,2}}, \d{{4}}\b")
# Once the two forms that can be checked are taken out, anything else that reads as a date cannot be checked.
# "May" is also a verb, so on its own it is flagged only beside a number or a word of time.
_NOT_MAY = MONTHS.replace("May|", "")
LOOSE_RE = re.compile(
    rf"\b(?:{_NOT_MAY})\b"
    r"|\bMay \d|\b\d{1,2}(?:st|nd|rd|th)? (?:of )?May\b"
    r"|\b(?:in|since|during|by|until|before|after|from|of|early|late|mid|last|this|next) May\b"
    r"|\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.? \d"
    r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
    r"|\b\d{1,2}\.\d{1,2}\.\d{2,4}\b"
)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
MONEY_RE = re.compile(
    r"(?:US\$|USD\s?|\$)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|thousand|m|k)\b)?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?(?:million|thousand|m|k)?\s?(?:dollars|USD)\b",
    re.IGNORECASE,
)
TOKEN_RE = ai_adviser.TOKEN_RE
PROVIDER_PACKAGE = {"anthropic": "anthropic", "openai": "openai", "google": "google.genai"}


class AskError(Exception):
    """The question cannot be asked as typed. The message is safe to show."""


# ----------------------------------------------------------------------------- settings and state


def settings() -> dict:
    return load_all()["ask"]


def model_id(cfg: dict | None = None) -> str:
    cfg = cfg or load_all()
    return (cfg["ask"].get("ask_model") or cfg["ai_reader"].get("reader_model") or "").strip()


def answers_path() -> Path:
    """Where passed answers are kept. Beside the data when CALDER_DATA_DIR points elsewhere (the tests),
    so a test never reads or changes the answers saved on this computer."""
    if os.environ.get("CALDER_DATA_DIR"):
        return data_root() / "ai_answers" / "ask.jsonl"
    return PROJECT / settings()["answers_file"]


def repository_answers() -> Path:
    """The answers that come with the tool: asked once, checked, and kept in the repository, so every
    computer finds them and the same question on the same record needs no call and no internet."""
    return PROJECT / settings()["answers_file"]


def saved_rows(path: Path | None = None) -> dict[str, dict]:
    """Every saved answer for the chosen model: the ones that come with the tool, then the ones saved on
    this computer (which win when both hold the same question on the same record)."""
    cfg = load_all()
    model, version = model_id(cfg), cfg["ask"]["prompt_version"]
    if not model:
        return {}
    found = load_saved(repository_answers(), model, version)
    own = path or answers_path()
    if own != repository_answers():
        found.update(load_saved(own, model, version))
    return found


def saved_for() -> list[dict]:
    """Which company and review date each saved answer is for: [{"account_id", "review"}], no duplicates.
    The page uses it to say where a saved answer can be seen when a new question cannot be asked."""
    seen, out = set(), []
    for row in saved_rows().values():
        pair = (row.get("account_id") or "", (row.get("review_date") or "")[:10])
        if all(pair) and pair not in seen:
            seen.add(pair)
            out.append({"account_id": pair[0], "review": pair[1]})
    return sorted(out, key=itemgetter("review", "account_id"))


def may_ask(user: dict, row: dict) -> bool:
    """A role that may ask (config/roles.yaml), on a company this person may open."""
    return access.can_ask(user) and (access.scope(user) == "all" or access.owns(user, row.get("owner")))


def state(cfg: dict | None = None) -> dict:
    """Can a new question be sent to the model from this computer? Never a key value: only whether one is set."""
    cfg = cfg or load_all()
    model = model_id(cfg)
    if not model:
        return {"ready": False, "model": "", "why": "no AI model has been chosen (reader_model in config/ai_reader.yaml is empty)"}
    try:
        key_name = _model_settings(cfg, model)["key_env"]
        has_key = bool(_key_for(model, cfg))
    except (AIReaderError, KeyError):
        return {"ready": False, "model": model, "why": f"the model {model} is not in the list of models in config/ai_reader.yaml"}
    if not has_key:
        return {"ready": False, "model": model, "why": f"{key_name} is not set on this computer (put it in .env and start the dashboard again)"}
    package = PROVIDER_PACKAGE.get(split_model(model)[0], "")
    try:
        found = bool(package) and importlib.util.find_spec(package) is not None
    except (ImportError, ValueError):
        found = False
    if not found:
        return {"ready": False, "model": model, "why": f"the package for {model} is not installed (pip install -r requirements-ai.txt)"}
    return {"ready": True, "model": model, "why": ""}


def rehearsed(company: str) -> list[str]:
    return [str(text).replace("{company}", company) for text in settings().get("rehearsed") or []]


# ----------------------------------------------------------------------------- what is sent


def packet(conn, account_id: str, review: str, cfg: dict | None = None):
    """The company's record as the model gets it, and how its ids map back to the database.

    Returns (packet, keys, names) or None when the rules chose no step. The record and question ids are
    numbered inside this company's own record, in an order that does not depend on any other company,
    so the same record gives the same packet whatever else is on the list. A saved answer stays valid.
    """
    cfg = cfg or load_all()
    rec = conn.execute("SELECT * FROM recommendations WHERE account_id = ? AND review_date = ?", (account_id, review)).fetchone()
    assessment = conn.execute("SELECT * FROM account_assessments WHERE account_id = ? AND review_date = ?", (account_id, review)).fetchone()
    if not rec or not assessment:
        return None
    names = ai_adviser._name_map(conn, account_id)

    def strip(text) -> str:
        return ai_adviser._strip(text or "", names)

    rows = _records(conn, account_id, review, cfg)
    records = sorted(
        ({"signal_id": row["signal_id"], "date": (row["occurred_at"] or "")[:10], "summary": strip(row["summary"]) + (" (probable match)" if row.get("match_confidence") == "probable" else "")} for row in rows),
        key=lambda item: (item["date"], item["summary"]),
    )
    questions = sorted(
        ({"statement_id": row["statement_id"], "text": strip(ai_adviser._question_body(row["text"]))} for row in ai_adviser.open_questions(conn, account_id, review)),
        key=lambda item: item["text"],
    )
    keys = {"records": {}, "questions": {}}
    sent_records, sent_questions = [], []
    for number, item in enumerate(records, start=1):
        keys["records"][f"R{number}"] = item["signal_id"]
        sent_records.append({"id": f"R{number}", "date": item["date"], "summary": item["summary"]})
    for number, item in enumerate(questions, start=1):
        keys["questions"][f"Q{number}"] = item["statement_id"]
        sent_questions.append({"id": f"Q{number}", "text": item["text"]})
    sent = {
        "review_date": review,
        "state": {"stage": display_stage(cfg, assessment["stage"]), "trend": assessment["trend"], "confidence": assessment["confidence"]},
        "step": {"action_id": rec["action_id"], "title": strip(rec["title"]), "reason": strip(rec["reason"])},
        "records": sent_records,
        "open_questions": sent_questions,
    }
    return sent, keys, names


def _records(conn, account_id: str, review: str, cfg: dict) -> list[dict]:
    """The records the model is given: the ones the rules' decisions rest on, then the newest, up to the limit.

    Like the adviser, only records that had happened and arrived by the review date, and only their
    rule-written summaries. Unlike the adviser, the newest come first, because a question about what is
    happening needs the last few records. The kinds named in leave_out are not sent.
    """
    conf = cfg["ask"]
    skip = set(conf.get("leave_out") or [])
    rows = [
        dict(row)
        for row in conn.execute(
            """
            SELECT signal_id, signal_type, occurred_at, received_at, summary, match_confidence
            FROM signals
            WHERE account_id = ? AND occurred_at <= ? AND received_at <= ?
            ORDER BY occurred_at DESC, signal_id DESC
            """,
            (account_id, review, review),
        )
    ]
    rows = [row for row in rows if row.get("summary") and "{" not in row["summary"] and row["signal_type"] not in skip]
    behind = {row[0] for row in conn.execute("SELECT signal_id FROM decision_evidence WHERE account_id = ? AND review_date = ? AND signal_id IS NOT NULL", (account_id, review))}
    first = [row for row in rows if row["signal_id"] in behind]
    rest = [row for row in rows if row["signal_id"] not in behind]
    return (first + rest)[: int(conf["max_records_sent"])]


def clean_question(question: str, names: dict[str, str]) -> str:
    """The question as it is sent: on one line, with every company and person name replaced."""
    text = " ".join("".join(ch for ch in (question or "") if ch.isprintable() or ch.isspace()).split())
    if not text:
        raise AskError("Type a question first.")
    limit = int(settings().get("max_question_chars") or 300)
    if len(text) > limit:
        raise AskError(f"The question is {len(text)} characters long. Keep it under {limit}.")
    return ai_adviser._strip(text, names)


def body_text(sent: dict, question: str) -> str:
    lines = [
        f"Review date: {sent['review_date']}",
        f"{STATE} | Stage: {sent['state']['stage']}. Trend: {sent['state']['trend']}. Confidence: {sent['state']['confidence']}.",
        f"{STEP} | Chosen next step {sent['step']['action_id']}: {sent['step']['title']} Reason given by the playbook: {sent['step']['reason']}",
        "Records on file (id | date | summary):",
    ]
    lines += [f"- {row['id']} | {row['date']} | {row['summary']}" for row in sent["records"]] or ["- none"]
    lines.append("Open questions (id | text):")
    lines += [f"- {row['id']} | {row['text']}" for row in sent["open_questions"]] or ["- none"]
    lines.append(f"Question: {question}")
    return "\n".join(lines)


def digest(sent: dict, question: str) -> str:
    """One key for one question on one record. Capital letters, spacing and the last full stop or question mark do not matter."""
    asked = re.sub(r"[\s?!.]+$", "", " ".join(question.lower().split()))
    return sha256_text(json.dumps({"record": sent, "question": asked}, sort_keys=True))


def answer_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["can_answer", "stage", "action_id", "sentences"],
        "properties": {
            "can_answer": {"type": "boolean"},
            "stage": {"type": "string"},
            "action_id": {"type": "string"},
            "sentences": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text", "sources"],
                    "properties": {"text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}}},
                },
            },
        },
    }


def estimate(conn, account_id: str, review: str, cfg: dict | None = None) -> dict:
    """What one question sends and costs at most: every try the settings allow, each with a full-length answer."""
    cfg = cfg or load_all()
    conf = cfg["ask"]
    built = packet(conn, account_id, review, cfg)
    body = body_text(built[0], "x" * int(conf.get("max_question_chars") or 300)) if built else ""
    tries = 1 + int(conf.get("retries") or 0)
    prompt_tokens = int((len(conf["instructions"]) + len(body)) / 4) + 300
    usage = {"input": prompt_tokens * tries, "output": int(conf["max_output_tokens"]) * tries}
    model = model_id(cfg)
    try:
        prices = _model_settings(cfg, model)["price_per_million"] if model else {}
    except AIReaderError:
        prices = {}
    return {"model": model, "calls": tries, "records": len(built[0]["records"]) if built else 0, "cost": estimate_cost(usage, prices)}


# ----------------------------------------------------------------------------- the fact check


def _dates_in(text: str) -> set[str]:
    """Every date in a text, in both forms the check accepts."""
    found = set(ISO_RE.findall(text)) | set(LONG_RE.findall(text))
    for iso in ISO_RE.findall(text):
        found.add(long_date(iso))
    return found


def _amount(text: str) -> float | None:
    """A written amount as a number of dollars, or None when it cannot be read as one."""
    low = text.lower().replace("us$", "").replace("usd", "").replace("dollars", "").replace("$", "").replace(",", "").strip()
    scale = 1.0
    for word, factor in (("million", 1_000_000.0), ("thousand", 1_000.0), ("m", 1_000_000.0), ("k", 1_000.0)):
        if low.endswith(word):
            low, scale = low[: -len(word)].strip(), factor
            break
    try:
        return float(low) * scale
    except ValueError:
        return None


def _amounts_in(text: str) -> set[float]:
    return {value for value in (_amount(found) for found in MONEY_RE.findall(text)) if value is not None}


def _validate(parsed) -> list[str]:
    if not isinstance(parsed, dict):
        return ["the answer is not an object"]
    if set(parsed) != {"can_answer", "stage", "action_id", "sentences"}:
        return [f"the answer has the fields {sorted(parsed)}"]
    if not isinstance(parsed["can_answer"], bool) or not isinstance(parsed["stage"], str) or not isinstance(parsed["action_id"], str):
        return ["can_answer, stage or action_id has the wrong type"]
    if not isinstance(parsed["sentences"], list):
        return ["sentences is not a list"]
    for index, item in enumerate(parsed["sentences"], start=1):
        if not isinstance(item, dict) or set(item) != {"text", "sources"}:
            return [f"sentence {index} does not have exactly text and sources"]
        if not isinstance(item["text"], str) or not isinstance(item["sources"], list) or not all(isinstance(i, str) for i in item["sources"]):
            return [f"sentence {index} has the wrong types"]
    return []


def check(parsed, sent: dict, names: dict[str, str], cfg: dict | None = None) -> dict:
    """Every check an answer must pass before it is shown.

    Returns {"invalid": the answer is not in the agreed shape, "cannot": the model said the record does
    not answer the question, "problems": what failed, in plain words}. No problem and not cannot = shown.
    """
    cfg = cfg or load_all()
    conf = cfg["ask"]
    problems = _validate(parsed)
    if problems:
        return {"invalid": True, "cannot": False, "problems": problems}
    # The stage is the rules' own word, repeated. A full stop or a space after it is not a change of stage
    # (a live answer came back as "Verbal win." on November 15, 2026 and was refused for it).
    if str(parsed["stage"]).strip().rstrip(".").strip() != sent["state"]["stage"]:
        problems.append(f"the stage was changed to {parsed['stage']!r}; the rules say {sent['state']['stage']}")
    if parsed["action_id"] != sent["step"]["action_id"]:
        problems.append(f"the next step was changed to {parsed['action_id']!r}; the rules chose {sent['step']['action_id']}")
    if not parsed["can_answer"] or not parsed["sentences"]:
        return {"invalid": False, "cannot": True, "problems": problems}
    records = {row["id"]: row for row in sent["records"]}
    questions = {row["id"]: row for row in sent["open_questions"]}
    review = sent["review_date"]
    max_sentences = int(conf.get("max_sentences") or 8)
    max_words = int(conf.get("max_words_per_sentence") or 40)
    forecast = [str(word).lower() for word in conf.get("forecast_words") or []]
    if len(parsed["sentences"]) > max_sentences:
        problems.append(f"{len(parsed['sentences'])} sentences; the limit is {max_sentences}")
    for index, item in enumerate(parsed["sentences"], start=1):
        text, sources = item["text"], item["sources"]
        where = f"sentence {index}"
        if not text.strip():
            problems.append(f"{where} is empty")
            continue
        if not sources:
            problems.append(f"{where} cites nothing")
        cited_text = []
        allowed_dates = {review, long_date(review)}
        allowed_years = {review[:4]}
        for source in sources:
            if source in records:
                row = records[source]
                cited_text.append(row["summary"])
                allowed_dates |= {row["date"], long_date(row["date"])} | _dates_in(row["summary"])
                allowed_years.add(row["date"][:4])
            elif source in questions:
                cited_text.append(questions[source]["text"])
                allowed_dates |= _dates_in(questions[source]["text"])
            elif source not in (STATE, STEP):
                problems.append(f"{where} cites {source}, which is not on this company's record on this date")
        if TOKEN_RE.search(text):
            problems.append(f"{where} has an unfilled {{token}}")
        if len(text.split()) > max_words:
            problems.append(f"{where} has {len(text.split())} words; the limit is {max_words}")
        if any(name and re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE) for name in names):
            problems.append(f"{where} names a company or a person")
        low = text.lower()
        if any((word in low) if not word.isalpha() else re.search(rf"\b{re.escape(word)}\b", low) for word in forecast):
            problems.append(f"{where} reads as a forecast")
        # a date in a sentence must be on a record or a question that same sentence cites
        for found in ISO_RE.findall(text) + LONG_RE.findall(text):
            if found not in allowed_dates:
                problems.append(f"{where} gives the date {found}, which is not on a record it cites")
        rest = LONG_RE.sub(" ", ISO_RE.sub(" ", text))
        if LOOSE_RE.search(rest):
            problems.append(f"{where} gives a date in a way that cannot be checked")
        for year in YEAR_RE.findall(MONEY_RE.sub(" ", rest)):
            if year not in allowed_years:
                problems.append(f"{where} gives the year {year}, which is not on a record it cites")
        # and so must an amount
        allowed_amounts = set()
        for source_text in cited_text:
            allowed_amounts |= _amounts_in(source_text)
        for found in MONEY_RE.findall(text):
            value = _amount(found)
            if value is None or value not in allowed_amounts:
                problems.append(f"{where} gives the amount {found.strip()}, which is not on a record it cites")
    return {"invalid": False, "cannot": False, "problems": sorted(set(problems), key=problems.index)}


# ----------------------------------------------------------------------------- saved answers


def load_saved(path: Path, model: str, prompt_version: str) -> dict[str, dict]:
    found = {}
    if not path.exists():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("model") != model or row.get("prompt_version") != prompt_version:
            continue
        found[row.get("request_sha256") or ""] = row
    return found


# ----------------------------------------------------------------------------- asking


def ask(conn, account_id: str, review: str, question: str, allow_live: bool = False, sender=None, path: Path | None = None, sleeper=time.sleep) -> dict:
    """Answer one question about one company from its record on one review date.

    allow_live: the person has seen the cost and ticked the box. Without it only a saved answer is used.
    sender(body) -> (text, usage, finish) stands in for the model in tests.

    Returns {"status": "answered" | "cannot" | "failed" | "unavailable", ...}. Only "answered" carries
    sentences. Nothing is written but the answers file, and only for an answer that passed every check.
    """
    cfg = load_all()
    conf = cfg["ask"]
    out = {"status": "unavailable", "question": " ".join((question or "").split()), "review": review, "account_id": account_id, "saved": False, "calls": 0, "cost": 0.0, "problems": [], "sentences": [], "why": ""}
    built = packet(conn, account_id, review, cfg)
    if built is None:
        out["why"] = "The rules chose no step for this company on this date, so there is nothing to answer from."
        return out
    sent, keys, names = built
    asked = clean_question(question, names)
    key = digest(sent, asked)
    model = model_id(cfg)
    out["model"] = model
    path = path or answers_path()
    rows = saved_rows(path) if model else {}
    row = rows.get(key)
    if row is not None:
        parsed, bad = _parse_json(row.get("raw_text") or "")
        checked = {"invalid": True, "cannot": False, "problems": ["the saved answer is not valid JSON"]} if bad else check(parsed, sent, names, cfg)
        out.update({"saved": True, "created_at": row.get("created_at") or ""})
        return _finish(out, parsed, checked, conn, keys, sent)
    if not allow_live:
        # a saved answer fits one record exactly: when a file or a note changed the record, the AI must answer again
        changed = any(old.get("account_id") == account_id and old.get("question") == asked and (old.get("review_date") or "")[:10] == review for old in rows.values())
        out["changed"] = changed
        out["why"] = (
            "The records of this company changed after this question was answered, so the saved answer is not used."
            if changed
            else "This question has no saved answer for this company on this date."
        )
        return out
    if not model:
        out["why"] = "No AI model has been chosen."
        return out
    if sender is None and not _key_for(model, cfg):
        out["why"] = f"The key for {model} is not on this computer."
        return out
    body = body_text(sent, asked)
    total = empty_usage()
    client = None
    parsed, checked, text, finish = None, {"invalid": True, "cannot": False, "problems": []}, "", ""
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
            checked = {"invalid": True, "cannot": False, "problems": ["the answer is not valid JSON"]} if bad else check(parsed, sent, names, cfg)
            if not checked["invalid"] and not checked["problems"]:
                break
            if attempt + 1 < tries:
                body = body_text(sent, asked) + "\nYour last answer was not accepted: " + "; ".join(checked["problems"][:5]) + ". Answer again and fix this."
    except Exception as exc:  # noqa: BLE001 (no internet, a refused call, a missing package: say which kind, never the message)
        out["cost"] = estimate_cost(total, _prices(cfg, model))
        out["why"] = f"The AI could not be reached ({type(exc).__name__}). Nothing was saved."
        return out
    out["cost"] = estimate_cost(total, _prices(cfg, model))
    if not checked["invalid"] and not checked["problems"]:
        # only an answer that passed is kept; a failed one is asked again next time
        append_answer(path, {
            "account_id": account_id,
            "review_date": review,
            "question": asked,
            "request_sha256": key,
            "model": model,
            "prompt_version": conf["prompt_version"],
            "schema_sha256": schema_sha256(answer_schema()),
            "raw_text": text,
            "finish_reason": finish,
            "usage": total,
            "created_at": _now(),
        })
    return _finish(out, parsed, checked, conn, keys, sent)


def _prices(cfg: dict, model: str) -> dict:
    try:
        return _model_settings(cfg, model)["price_per_million"]
    except AIReaderError:
        return {}


def _finish(out: dict, parsed, checked: dict, conn, keys: dict, sent: dict) -> dict:
    if checked["invalid"] or checked["problems"]:
        out.update({"status": "failed", "problems": checked["problems"]})
    elif checked["cannot"]:
        out["status"] = "cannot"
    else:
        sentences = [{"text": item["text"].strip(), "sources": list(dict.fromkeys(item["sources"]))} for item in parsed["sentences"]]
        out.update({"status": "answered", "sentences": sentences, "cited": cited(conn, keys, sent, sentences)})
    return out


def cited(conn, keys: dict, sent: dict, sentences: list[dict]) -> list[dict]:
    """What the answer rests on, in the order it is first cited, numbered from 1, each with where it is in the data:
    the file, the row, the reference, who or what produced it, and the row's own fields."""
    order = list(dict.fromkeys(source for item in sentences for source in item["sources"]))
    signal_ids = [keys["records"][source] for source in order if source in keys["records"]]
    described = describe_records(conn, signal_ids)
    rows = {}
    if signal_ids:
        marks = ",".join("?" * len(signal_ids))
        for row in conn.execute(
            f"SELECT s.signal_id, rr.payload_json FROM signals s JOIN records r ON r.record_id = s.record_id LEFT JOIN raw_records rr ON rr.raw_id = r.raw_id WHERE s.signal_id IN ({marks})",
            signal_ids,
        ):
            rows[row["signal_id"]] = {name: str(value) for name, value in (loads(row["payload_json"]) or {}).items() if str(value or "").strip()}
    questions = {row["id"]: row["text"] for row in sent["open_questions"]}
    out = []
    for number, source in enumerate(order, start=1):
        if source in keys["records"]:
            signal_id = keys["records"][source]
            item = described.get(signal_id) or {}
            out.append({
                "n": number, "id": source, "kind": "record",
                "when": item.get("occurred_at") or "", "received": item.get("received_at") or "",
                "label": item.get("label") or "Record", "summary": item.get("summary") or "", "quote": item.get("quote") or "",
                "file": item.get("file") or "", "row": item.get("row"), "reference": item.get("reference") or "",
                "basis": item.get("basis") or "", "assertion": item.get("assertion") or "", "method": item.get("method") or "",
                "fields": rows.get(signal_id) or {},
            })
        elif source in questions:
            out.append({"n": number, "id": source, "kind": "question", "text": questions[source]})
        elif source == STATE:
            state_now = sent["state"]
            out.append({"n": number, "id": source, "kind": "state", "text": f"{state_now['stage']}, {state_now['trend']}, {state_now['confidence']} confidence"})
        else:
            out.append({"n": number, "id": source, "kind": "step", "text": sent["step"]["title"]})
    return out
