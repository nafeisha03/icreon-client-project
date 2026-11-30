"""Trace a decision back to its source: Next action → Rule → Signals → Records → File.

The links are written by the rules themselves (decision_evidence, filled by stages.py and
recommend.py). This module only reads them and describes each record: when it happened and
arrived, which file and row it came from, its reference id, who or what produced it (the basis),
and how it was read (a named field, the phrase list, or the AI with its quote).

Traced is not the same as verified. A seller's note can be wrong; two entries by people at the
firm are not two independent confirmations. The trace says so.
"""

from __future__ import annotations

import json

from calder_abm.config_loader import load_all
from calder_abm.text import stage_label
from calder_abm.util import long_date


def _loads(text) -> dict:
    try:
        return json.loads(text or "{}") or {}
    except (TypeError, ValueError):
        return {}


def rule_texts(cfg: dict) -> dict[str, str]:
    """Plain words for every rule id the trace can name."""
    rules = cfg["stage_rules"]
    texts = {row["id"]: row["text"] for row in rules["stage_rules"]}
    for row in rules["trend_rules"]:
        texts.setdefault(row["id"], row["text"])
    texts["TRD-STEADY-ACTIVE"] = next(
        (row["text"] for row in rules["trend_rules"] if row["id"] == "TRD-STEADY" and row.get("when") != "signed_or_lost"),
        texts.get("TRD-STEADY", ""),
    )
    for row in rules["confidence_checks"]:
        texts[row["id"]] = row["text"]
    for row in rules["insufficient"]:
        texts[row["id"]] = row["text"]
    words = (cfg.get("trace") or {}).get("words") or {}
    texts["CONF-CLEAR"] = words.get("conf_clear", "Every confidence check passed.")
    for match, row in ((cfg.get("trace") or {}).get("actions") or {}).items():
        texts[f"match:{match}"] = row.get("text") or ""
    return texts


def describe_records(conn, signal_ids, cfg: dict | None = None) -> dict[int, dict]:
    """One description per signal: when it happened and arrived, its opportunity, file, row, reference, basis,
    whose statement it is (assertion), how it was read (method) and the words it rests on."""
    cfg = cfg or load_all()
    trace_cfg = cfg.get("trace") or {}
    sources = trace_cfg.get("sources") or {}
    words = trace_cfg.get("words") or {}
    model = cfg["signal_by_id"]
    ids = sorted({int(i) for i in signal_ids if i})
    if not ids:
        return {}
    out = {}
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"""
        SELECT s.signal_id, s.signal_type, s.occurred_at, s.received_at, s.summary, s.source_file, s.record_id,
               s.match_confidence, s.attributes_json AS signal_attrs, s.opportunity_id AS signal_opp,
               r.opportunity_id AS record_opp, r.attributes_json AS record_attrs, rr.source_row, rr.payload_json,
               o.opportunity_id AS opp_id, o.opportunity_name AS opp_name
        FROM signals s
        JOIN records r ON r.record_id = s.record_id
        LEFT JOIN raw_records rr ON rr.raw_id = r.raw_id
        LEFT JOIN opportunities o ON o.opportunity_id = COALESCE(s.opportunity_id, r.opportunity_id)
        WHERE s.signal_id IN ({marks})
        """,
        ids,
    ).fetchall()
    phrases = {}
    record_ids = sorted({row["record_id"] for row in rows if row["source_file"] == "notes.csv"})
    if record_ids:
        rmarks = ",".join("?" * len(record_ids))
        for row in conn.execute(
            f"SELECT record_id, signal_type, phrase, sentence FROM notes_findings WHERE category = 'matched' AND record_id IN ({rmarks})",
            record_ids,
        ):
            phrases[(row["record_id"], row["signal_type"])] = (row["phrase"], row["sentence"])
    for row in rows:
        signal_attrs = _loads(row["signal_attrs"])
        record_attrs = _loads(row["record_attrs"])
        raw = _loads(row["payload_json"])
        source = sources.get(row["source_file"]) or {"basis": "Record", "seller": False, "column": ""}
        basis = source.get("basis") or "Record"
        assertion = source.get("assertion") or ""
        column = source.get("column") or ""
        if row["signal_type"] == "crm_stage_claim":
            basis = trace_cfg.get("crm_claim_basis") or basis
            assertion = trace_cfg.get("crm_claim_assertion") or assertion
        elif row["source_file"] == "crm_opportunities.csv":
            column = trace_cfg.get("crm_outcome_column") or column
        quote = ""
        if signal_attrs.get("read_by") == "ai":
            method = words.get("ai_method", "Read by AI (needs review)")
            quote = signal_attrs.get("quote") or ""
        elif row["source_file"] == "notes.csv":
            phrase, sentence = phrases.get((row["record_id"], row["signal_type"]), ("", ""))
            method = words.get("phrase_method", "Phrase list: “{phrase}”").format(phrase=phrase) if phrase else words.get("column_method", "The {column} field").format(column="body")
            quote = sentence or signal_attrs.get("detail") or ""
        else:
            method = words.get("column_method", "The {column} field").format(column=column) if column else ""
            quote = signal_attrs.get("detail") or ""
        reference = (
            record_attrs.get("source_id")
            or row["record_opp"]
            or row["signal_opp"]
            or raw.get("contact_id")
            or raw.get("opportunity_id")
            or ""
        )
        out[row["signal_id"]] = {
            "id": f"R{row['signal_id']}",
            "signal_type": row["signal_type"],
            "label": (model.get(row["signal_type"]) or {}).get("label") or row["signal_type"],
            "occurred_at": (row["occurred_at"] or "")[:10],
            "received_at": (row["received_at"] or "")[:10],
            "summary": row["summary"] or "",
            "quote": quote,
            "file": row["source_file"],
            "row": row["source_row"],
            "reference": reference,
            "basis": basis,
            "assertion": assertion,
            "opportunity_id": row["signal_opp"] or row["record_opp"] or "",
            "opportunity": row["opp_name"] or "",
            "opportunity_on_file": bool(row["opp_id"]),
            "seller": bool(source.get("seller")),
            "method": method,
            "read_by_ai": signal_attrs.get("read_by") == "ai",
            "probable": row["match_confidence"] == "probable",
        }
    return out


def _evidence(conn, review: str, account_id: str | None = None) -> dict:
    """{account: {decision: [(rule, signal_id), ...]}} for one review date."""
    sql = "SELECT account_id, decision, rule_id, signal_id FROM decision_evidence WHERE review_date = ? AND decision IN ('stage', 'trend', 'confidence', 'action')"
    args: list = [review]
    if account_id:
        sql += " AND account_id = ?"
        args.append(account_id)
    out: dict = {}
    try:
        rows = conn.execute(sql + " ORDER BY evidence_id", args).fetchall()
    except Exception:  # a database built before the trace existed
        return out
    for row in rows:
        out.setdefault(row["account_id"], {}).setdefault(row["decision"], []).append((row["rule_id"], row["signal_id"]))
    return out


def _ids(pairs) -> list[int]:
    seen = []
    for _rule, signal_id in pairs or []:
        if signal_id and signal_id not in seen:
            seen.append(signal_id)
    return seen


def _rule_of(pairs) -> str:
    return (pairs or [("", None)])[0][0] or ""


def trace_for(assessment: dict, recommendation: dict | None, pairs: dict, playbook_match: dict[str, str]) -> dict:
    """The compact trace for one company at one review date: rule ids and signal ids, no prose."""
    confidence_rules = []
    for rule, signal_id in pairs.get("confidence") or []:
        found = next((item for item in confidence_rules if item["rule"] == rule), None)
        if not found:
            found = {"rule": rule, "ids": []}
            confidence_rules.append(found)
        if signal_id and signal_id not in found["ids"]:
            found["ids"].append(signal_id)
    trend_rule = _rule_of(pairs.get("trend"))
    if trend_rule == "TRD-STEADY" and assessment.get("stage") not in ("Signed Agreement", "Lost"):
        trend_rule = "TRD-STEADY-ACTIVE"
    action_rule = _rule_of(pairs.get("action")) or (recommendation or {}).get("action_id") or ""
    return {
        "action": {"rule": action_rule, "match": playbook_match.get(action_rule, ""), "ids": _ids(pairs.get("action"))},
        "stage": {"rule": _rule_of(pairs.get("stage")) or assessment.get("stage_rule") or "", "ids": _ids(pairs.get("stage"))},
        "trend": {"rule": trend_rule or assessment.get("trend_rule") or "", "ids": _ids(pairs.get("trend"))},
        "confidence": confidence_rules,
    }


def not_independent(records: list[dict]) -> bool:
    """Two or more records, every one typed by someone at the firm."""
    return len(records) >= 2 and all(record.get("seller") for record in records)


def traces_for_review(conn, review: str, cfg: dict | None = None) -> tuple[dict, set[int]]:
    """Compact traces for every company at one review date, and every signal id they cite."""
    cfg = cfg or load_all()
    playbook_match = {row["id"]: row["match"] for row in cfg["action_playbook"]["rules"]}
    assessments = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))}
    recs = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM recommendations WHERE review_date = ?", (review,))}
    evidence = _evidence(conn, review)
    traces = {}
    cited: set[int] = set()
    for account_id, assessment in assessments.items():
        trace = trace_for(assessment, recs.get(account_id), evidence.get(account_id) or {}, playbook_match)
        traces[account_id] = trace
        for part in ("action", "stage", "trend"):
            cited.update(trace[part]["ids"])
        for item in trace["confidence"]:
            cited.update(item["ids"])
    return traces, cited


def build(conn, account_id: str, review: str, cfg: dict | None = None, limit: int = 4) -> dict:
    """The full, readable trace for one company at one review date. Used by the dashboard and the tests."""
    cfg = cfg or load_all()
    words = (cfg.get("trace") or {}).get("words") or {}
    texts = rule_texts(cfg)
    playbook = {row["id"]: row for row in cfg["action_playbook"]["rules"]}
    assessment = conn.execute("SELECT * FROM account_assessments WHERE account_id = ? AND review_date = ?", (account_id, review)).fetchone()
    if not assessment:
        return {}
    assessment = dict(assessment)
    rec = conn.execute("SELECT * FROM recommendations WHERE account_id = ? AND review_date = ?", (account_id, review)).fetchone()
    rec = dict(rec) if rec else {}
    pairs = _evidence(conn, review, account_id).get(account_id) or {}
    compact = trace_for(assessment, rec, pairs, {key: row["match"] for key, row in playbook.items()})
    all_ids = set(compact["action"]["ids"]) | set(compact["stage"]["ids"]) | set(compact["trend"]["ids"])
    for item in compact["confidence"]:
        all_ids |= set(item["ids"])
    described = describe_records(conn, all_ids, cfg)

    def records(ids):
        chosen = [described[i] for i in ids if i in described]
        chosen.sort(key=lambda r: (r["occurred_at"], r["id"]))
        return chosen[-limit:], len(chosen)

    def part(title, value, rule, ids):
        shown, total = records(ids)
        return {
            "title": title,
            "value": value,
            "rule": rule,
            "rule_text": texts.get(rule, ""),
            "records": shown,
            "more": max(0, total - len(shown)),
            "no_record": words.get("no_record", "") if not ids else "",
            "not_independent": words.get("not_independent", "").format(n=total) if not_independent([described[i] for i in ids if i in described]) else "",
        }

    action_rule = compact["action"]["rule"]
    match = compact["action"]["match"]
    out = {
        "heading": words.get("heading", "How we got here"),
        "lede": words.get("lede", ""),
        "opportunity_missing": words.get("opportunity_missing", "not in the deal file"),
        "action": part("Next step", rec.get("title") or "", action_rule, compact["action"]["ids"]),
        "stage": part("Stage", stage_label(assessment["stage"]), compact["stage"]["rule"], compact["stage"]["ids"]),
        "trend": part("Trend", assessment["trend"], compact["trend"]["rule"], compact["trend"]["ids"]),
        "confidence": [part("Confidence", assessment["confidence"], item["rule"], item["ids"]) for item in compact["confidence"]],
    }
    out["action"]["rule_text"] = texts.get(f"match:{match}", "")
    for item in [out["action"], out["stage"], out["trend"], *out["confidence"]]:
        for record in item["records"]:
            record["when"] = long_date(record["occurred_at"])
            record["arrived"] = long_date(record["received_at"])
    return out
