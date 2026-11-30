"""Phase 4: a model explains the playbook's next step. The playbook still chooses it.

For each company at a review date the model gets the stage, the chosen action and its reason,
the eligible records (id, date, rule-written summary) and the open questions (id, text), with
every company and person name replaced. It returns a short explanation that cites record ids.

Code then checks the answer: the action id is unchanged; every cited record exists, belongs to
this company and had happened and arrived by the review date; every date and amount in the text
appears in those records or the reason; no name and no unfilled {token} appears; the open
questions cited are real. A draft that fails any check is not shown; the playbook step already on
the page stands, and the failure is recorded. A draft that passes is stored as INFERRED and
labelled "Draft: needs the account owner's approval". Nothing is sent anywhere.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from calder_abm.ai_adapters import (
    AIReaderError,
    empty_usage,
    live_client,
)
from calder_abm.ai_mode import mode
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
from calder_abm.db import insert_many
from calder_abm.paths import PROJECT
from calder_abm.text import inferred_sentence
from calder_abm.util import long_date

DRAFT_LABEL = "Draft: needs the account owner's approval. Written by AI from the records listed; the playbook step above is the official next step."

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE_RE = re.compile(rf"\b(?:{MONTHS}) \d{{1,2}}, \d{{4}}\b|\b\d{{4}}-\d{{2}}-\d{{2}}\b")
MONEY_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|m|k|thousand))?", re.I)
TOKEN_RE = re.compile(r"\{[^}]*\}")


# ----------------------------------------------------------------------------- page lines


def status_line(cfg: dict | None = None) -> str:
    cfg = cfg or load_all()
    chosen = _model_id(cfg) or "no model chosen yet"
    current = mode("adviser")
    if current == "saved":
        return f"Next-step drafts by AI: saved answers from {chosen}"
    if current == "live":
        return f"Next-step drafts by AI: live calls to {chosen}"
    return "Next-step drafts by AI: off"


def quality_line(conn) -> str:
    rows = [dict(row) for row in conn.execute("SELECT status FROM ai_drafts")]
    if not rows:
        return "No next-step drafts were written by AI."
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return (
        f"{counts.get('draft', 0)} next-step drafts passed every check and wait for approval. "
        f"{counts.get('rejected', 0)} failed a check and are not shown. "
        f"{counts.get('invalid', 0)} answers were invalid. {counts.get('missing', 0)} had no saved answer."
    )


# ----------------------------------------------------------------------------- the request


def _model_id(cfg: dict) -> str:
    settings = cfg["ai_adviser"]
    return (settings.get("adviser_model") or cfg["ai_reader"].get("reader_model") or "").strip()


def draft_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["action_id", "summary", "reasons", "open_question_ids"],
        "properties": {
            "action_id": {"type": "string"},
            "summary": {"type": "string"},
            "reasons": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text", "record_ids"],
                    "properties": {
                        "text": {"type": "string"},
                        "record_ids": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            "open_question_ids": {"type": "array", "items": {"type": "string"}},
        },
    }


def _name_map(conn, account_id: str) -> dict[str, str]:
    """Every name that must not reach the model, with what replaces it."""
    names = {}
    account = conn.execute("SELECT account_name FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
    if account and account["account_name"]:
        names[account["account_name"]] = "the company"
    for row in conn.execute("SELECT account_name FROM accounts"):
        names.setdefault(row["account_name"], "another company")
    for row in conn.execute("SELECT person_name, role FROM contacts WHERE account_id = ?", (account_id,)):
        if row["person_name"]:
            names[row["person_name"]] = f"the {row['role']}" if row["role"] else "a contact"
    for row in conn.execute("SELECT DISTINCT person_name, role FROM signals WHERE account_id = ? AND person_name <> ''", (account_id,)):
        if row["person_name"]:
            names.setdefault(row["person_name"], f"the {row['role']}" if row["role"] else "a contact")
    return names


def _strip(text: str, names: dict[str, str]) -> str:
    for name in sorted(names, key=len, reverse=True):
        if name:
            text = re.sub(re.escape(name), names[name], text, flags=re.I)
    # "the General Counsel, the General Counsel," reads once after a name became its role
    return re.sub(r"\b(the [A-Za-z ]+?), \1\b", r"\1", text)


def eligible_records(conn, account_id: str, review: str, limit: int) -> list[dict]:
    rows = [
        dict(row)
        for row in conn.execute(
            """
            SELECT signal_id, occurred_at, received_at, summary, counts_for_stage, match_confidence
            FROM signals
            WHERE account_id = ? AND occurred_at <= ? AND received_at <= ?
            ORDER BY counts_for_stage DESC, occurred_at DESC, signal_id DESC
            """,
            (account_id, review, review),
        )
    ]
    kept = [row for row in rows if row.get("summary") and "{" not in row["summary"]][:limit]
    kept.sort(key=lambda row: (row["occurred_at"], row["signal_id"]))
    return kept


def open_questions(conn, account_id: str, review: str) -> list[dict]:
    return [
        dict(row)
        for row in conn.execute(
            "SELECT statement_id, rule_id, text FROM statements WHERE account_id = ? AND review_date = ? AND kind = 'UNKNOWN' ORDER BY statement_id",
            (account_id, review),
        )
    ]


def build_packet(conn, cfg: dict, account_id: str, review: str) -> dict | None:
    """What the model is sent, with names replaced. None when the playbook chose nothing."""
    rec = conn.execute("SELECT * FROM recommendations WHERE account_id = ? AND review_date = ?", (account_id, review)).fetchone()
    assessment = conn.execute("SELECT * FROM account_assessments WHERE account_id = ? AND review_date = ?", (account_id, review)).fetchone()
    if not rec or not assessment:
        return None
    names = _name_map(conn, account_id)
    records = eligible_records(conn, account_id, review, int(cfg["ai_adviser"]["max_records_sent"]))
    questions = open_questions(conn, account_id, review)
    packet = {
        "review_date": review,
        "stage": assessment["stage"],
        "trend": assessment["trend"],
        "confidence": assessment["confidence"],
        "action": {"action_id": rec["action_id"], "title": _strip(rec["title"], names), "reason": _strip(rec["reason"], names)},
        "records": [
            {
                "id": f"R{row['signal_id']}",
                "date": row["occurred_at"],
                "summary": _strip(row["summary"], names) + (" (probable match)" if row.get("match_confidence") == "probable" else ""),
            }
            for row in records
        ],
        "open_questions": [{"id": f"Q{row['statement_id']}", "text": _strip(_question_body(row["text"]), names)} for row in questions],
    }
    return packet


def _question_body(text: str) -> str:
    if text.startswith("Unknown (") and "). " in text:
        return text.split("). ", 1)[1]
    return text


def packet_text(packet: dict) -> str:
    lines = [
        f"Review date: {packet['review_date']}",
        f"Stage: {packet['stage']}. Trend: {packet['trend']}. Confidence: {packet['confidence']}.",
        f"Chosen action {packet['action']['action_id']}: {packet['action']['title']}",
        f"Reason given by the playbook: {packet['action']['reason']}",
        "Records on file (id, date, summary):",
    ]
    lines += [f"- {row['id']} | {row['date']} | {row['summary']}" for row in packet["records"]] or ["- none"]
    lines.append("Open questions (id, text):")
    lines += [f"- {row['id']} | {row['text']}" for row in packet["open_questions"]] or ["- none"]
    return "\n".join(lines)


def request_for_draft(model_id: str, instructions: str, packet: dict, schema: dict, max_output_tokens: int, reasoning: dict | None) -> dict:
    from calder_abm.ai_adapters import request_for

    return request_for(model_id, instructions, packet_text(packet), schema, max_output_tokens, reasoning)


# ----------------------------------------------------------------------------- the fact check


def _validate(parsed) -> list[str]:
    if not isinstance(parsed, dict):
        return ["answer is not an object"]
    if set(parsed) != {"action_id", "summary", "reasons", "open_question_ids"}:
        return [f"answer has fields {sorted(parsed)}"]
    problems = []
    if not isinstance(parsed["action_id"], str) or not isinstance(parsed["summary"], str):
        problems.append("action_id or summary is not text")
    if not isinstance(parsed["reasons"], list) or not isinstance(parsed["open_question_ids"], list):
        return problems + ["reasons or open_question_ids is not a list"]
    for index, reason in enumerate(parsed["reasons"]):
        if not isinstance(reason, dict) or set(reason) != {"text", "record_ids"}:
            problems.append(f"reason {index} does not have exactly text and record_ids")
            continue
        if not isinstance(reason["text"], str) or not isinstance(reason["record_ids"], list) or not all(isinstance(i, str) for i in reason["record_ids"]):
            problems.append(f"reason {index} has the wrong types")
    if not all(isinstance(i, str) for i in parsed["open_question_ids"]):
        problems.append("open_question_ids are not text")
    return problems


def check_draft(parsed, packet: dict, names: dict[str, str], cfg: dict) -> dict:
    """Every check the combined recommendation asked for. Any failure means no draft is shown."""
    problems = _validate(parsed)
    if problems:
        return {"invalid": True, "problems": problems}
    settings = cfg["ai_adviser"]
    max_reasons = int(settings.get("max_reasons") or 4)
    max_words = int(settings.get("max_words_per_sentence") or 40)
    record_ids = {row["id"] for row in packet["records"]}
    question_ids = {row["id"] for row in packet["open_questions"]}
    sent_text = packet_text(packet)
    allowed_dates = set(DATE_RE.findall(sent_text))
    for row in packet["records"]:
        allowed_dates.add(row["date"])
        allowed_dates.add(long_date(row["date"]))
    allowed_dates.add(packet["review_date"])
    allowed_dates.add(long_date(packet["review_date"]))
    allowed_money = {m.replace(" ", "").lower() for m in MONEY_RE.findall(sent_text)}
    problems = []
    if parsed["action_id"] != packet["action"]["action_id"]:
        problems.append(f"the action was changed to {parsed['action_id']!r}; the playbook chose {packet['action']['action_id']}")
    if not parsed["reasons"]:
        problems.append("no reasons")
    if len(parsed["reasons"]) > max_reasons:
        problems.append(f"{len(parsed['reasons'])} reasons; the limit is {max_reasons}")
    all_text = [parsed["summary"]] + [reason["text"] for reason in parsed["reasons"]]
    for text in all_text:
        if TOKEN_RE.search(text):
            problems.append("an unfilled {token} in the text")
        if len(text.split()) > max_words:
            problems.append(f"a sentence has {len(text.split())} words; the limit is {max_words}")
        for name, _replacement in names.items():
            if name and re.search(rf"\b{re.escape(name)}\b", text, flags=re.I):
                problems.append("a name appears in the text")
                break
        for found in DATE_RE.findall(text):
            if found not in allowed_dates:
                problems.append(f"the date {found} is not in the records or the reason")
        for found in MONEY_RE.findall(text):
            if found.replace(" ", "").lower() not in allowed_money:
                problems.append(f"the amount {found.strip()} is not in the records or the reason")
    cited = []
    for index, reason in enumerate(parsed["reasons"]):
        if not reason["record_ids"]:
            problems.append(f"reason {index + 1} cites no record")
        for rid in reason["record_ids"]:
            if rid not in record_ids:
                problems.append(f"record {rid} is not on this company's file by the review date")
            else:
                cited.append(rid)
    for qid in parsed["open_question_ids"]:
        if qid not in question_ids:
            problems.append(f"open question {qid} is not one of this company's at this date")
    # duplicates are tidied, not failed
    ordered = sorted(set(problems), key=problems.index)
    return {"invalid": False, "problems": ordered, "cited": sorted(set(cited), key=lambda r: int(r[1:]))}


# ----------------------------------------------------------------------------- saved answers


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
        found[row["packet_sha256"]] = row
    return found


# ----------------------------------------------------------------------------- the pipeline step


def run(conn, review: str, sender=None, answers_path: Path | None = None, sleeper=time.sleep) -> dict:
    """Write AI drafts for one review date. Off does nothing. sender(packet_text) -> (text, usage, finish) is for tests."""
    if mode("adviser") == "off":
        return {"calls": 0, "usage": empty_usage(), "cost": 0.0, "drafts": 0}
    cfg = load_all()
    settings = cfg["ai_adviser"]
    which = (settings.get("review_dates") or "latest").strip().lower()
    from calder_abm.db import build_reviews

    reviews = build_reviews(conn, cfg)  # the list with added files can end on a later day than the demonstration
    if which == "latest" and reviews and review != reviews[-1]:
        return {"calls": 0, "usage": empty_usage(), "cost": 0.0, "drafts": 0}
    model_id = _model_id(cfg)
    path = answers_path or PROJECT / settings["answers_file"]
    if mode("adviser") == "live":
        if not model_id:
            raise AIReaderError("No model has been chosen yet. Set reader_model or adviser_model. Nothing was written.")
        if sender is None and not _key_for(model_id, cfg):
            key_name = _model_settings(cfg, model_id)["key_env"]
            raise AIReaderError(f"Live mode needs {key_name} in the environment. Nothing was written.")
    saved = load_saved(path, model_id, settings["prompt_version"]) if model_id else {}
    if model_id:
        # Answers whose dates were moved with the demonstration (42 days, by a script, no model call; each row
        # says so) are kept beside the answers file, in <name>_redated.jsonl, and are replayed too. They are in a
        # file of their own so that the answers file stays as it was: a computer that has added answers of its
        # own to it can still take the update. A new answer is only ever written to the answers file.
        for digest, row in load_saved(path.with_name(f"{path.stem}_redated{path.suffix}"), model_id, settings["prompt_version"]).items():
            saved.setdefault(digest, row)
    schema = draft_schema()
    instructions = settings["instructions"].strip()
    reasoning = {}
    if model_id:
        try:
            reasoning = _model_settings(cfg, model_id).get("reasoning") or {}
        except AIReaderError:
            reasoning = {}
    cap = int(settings["max_calls_per_run"])
    calls = 0
    total = empty_usage()
    client = None
    drafts = []
    statements = []
    account_ids = [row["account_id"] for row in conn.execute("SELECT account_id FROM recommendations WHERE review_date = ? ORDER BY account_id", (review,))]
    for account_id in account_ids:
        packet = build_packet(conn, cfg, account_id, review)
        if packet is None:
            continue
        names = _name_map(conn, account_id)
        digest = sha256_text(json.dumps(packet, sort_keys=True))
        answer = saved.get(digest)
        if answer is None and mode("adviser") == "live" and calls < cap and model_id:
            if sender is None:
                if client is None:
                    client = live_client(model_id, _key_for(model_id, cfg))
                payload = request_for_draft(model_id, instructions, packet, schema, int(settings["max_output_tokens"]), reasoning)
                text, usage, finish = call_model(model_id, payload, client, sleeper)
            else:
                text, usage, finish = sender(packet_text(packet))
            calls += 1
            _add_usage(total, usage)
            answer = {
                "account_id": account_id,
                "review_date": review,
                "packet_sha256": digest,
                "model": model_id,
                "prompt_version": settings["prompt_version"],
                "schema_sha256": schema_sha256(schema),
                "raw_text": text,
                "finish_reason": finish,
                "usage": usage,
                "created_at": _now(),
            }
            append_answer(path, answer)
            if float(settings.get("pace_seconds") or 0):
                sleeper(float(settings["pace_seconds"]))
        elif answer is None:
            drafts.append(_draft_row(account_id, review, packet, model_id, settings, "missing", None, [], ["no saved AI answer"]))
            continue
        parsed, bad = _parse_json(answer.get("raw_text") or "")
        if bad:
            drafts.append(_draft_row(account_id, review, packet, model_id, settings, "invalid", None, [], ["not valid JSON"]))
            continue
        checked = check_draft(parsed, packet, names, cfg)
        if checked["invalid"]:
            drafts.append(_draft_row(account_id, review, packet, model_id, settings, "invalid", None, [], checked["problems"]))
            continue
        if checked["problems"]:
            drafts.append(_draft_row(account_id, review, packet, model_id, settings, "rejected", parsed, checked["cited"], checked["problems"]))
            continue
        drafts.append(_draft_row(account_id, review, packet, model_id, settings, "draft", parsed, checked["cited"], []))
        statements.append(
            {
                "account_id": account_id,
                "review_date": review,
                "kind": "INFERRED",
                "rule_id": "AI-DRAFT",
                "text": inferred_sentence("AI-DRAFT", f"{parsed['summary']} {DRAFT_LABEL}"),
                "citation": ", ".join(checked["cited"]),
            }
        )
    insert_many(conn, "ai_drafts", drafts)
    insert_many(conn, "statements", statements)
    prices = {}
    if model_id:
        try:
            prices = _model_settings(cfg, model_id)["price_per_million"]
        except AIReaderError:
            prices = {}
    cost = estimate_cost(total, prices)
    if mode("adviser") == "live":
        print(f"AI adviser ({review}): {calls} calls, usage {total}, estimated cost ${cost:.4f} (upper bound).")
    return {"calls": calls, "usage": total, "cost": cost, "drafts": sum(1 for d in drafts if d["status"] == "draft")}


def _draft_row(account_id, review, packet, model_id, settings, status, parsed, cited, problems) -> dict:
    return {
        "account_id": account_id,
        "review_date": review,
        "action_id": packet["action"]["action_id"],
        "model": model_id,
        "prompt_version": settings["prompt_version"],
        "status": status,
        "summary": (parsed or {}).get("summary") or "",
        "reasons_json": json.dumps((parsed or {}).get("reasons") or [], ensure_ascii=False),
        "open_question_ids": ",".join((parsed or {}).get("open_question_ids") or []),
        "cited_ids": ",".join(cited),
        "problems": "; ".join(problems),
        "label": DRAFT_LABEL if status == "draft" else "",
    }


def drafts_for_review(conn, review: str) -> dict[str, dict]:
    """Drafts keyed by account, with the cited records resolved to dates and summaries."""
    out = {}
    try:
        rows = [dict(row) for row in conn.execute("SELECT * FROM ai_drafts WHERE review_date = ?", (review,))]
    except Exception:  # an older database without the table
        return out
    for row in rows:
        cited = []
        for rid in [i for i in (row.get("cited_ids") or "").split(",") if i]:
            signal = conn.execute("SELECT occurred_at, summary FROM signals WHERE signal_id = ?", (int(rid[1:]),)).fetchone()
            if signal:
                cited.append({"id": rid, "date": signal["occurred_at"], "summary": signal["summary"]})
        questions = []
        for qid in [i for i in (row.get("open_question_ids") or "").split(",") if i]:
            statement = conn.execute("SELECT text FROM statements WHERE statement_id = ?", (int(qid[1:]),)).fetchone()
            if statement:
                questions.append({"id": qid, "text": _question_body(statement["text"])})
        out[row["account_id"]] = {
            "status": row["status"],
            "action_id": row["action_id"],
            "summary": row["summary"],
            "reasons": json.loads(row["reasons_json"] or "[]"),
            "records": cited,
            "open_questions": questions,
            "problems": row["problems"],
            "label": row["label"],
            "model": row["model"],
        }
    return out
