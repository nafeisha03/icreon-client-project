"""Next action. The first matching rule in the playbook wins."""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.text import fee_text, inferred_sentence, review_label, stage_label
from calder_abm.util import loads, long_date


def run(conn, review: str) -> None:
    cfg = load_all()
    rules = cfg["action_playbook"]["rules"]
    accounts = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM accounts")}
    assessments = [dict(row) for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))]
    recs = []
    statements = []
    evidence = _evidence_by_account(conn, review)
    action_facts = (cfg.get("trace") or {}).get("actions") or {}
    action_rows = []
    for assessment in assessments:
        account = accounts[assessment["account_id"]]
        flags = loads(assessment["flags_json"])
        context = _context(account, assessment, flags, review)
        chosen = None
        for rule in rules:
            if _matches(rule["match"], assessment, flags, account):
                chosen = rule
                break
        if chosen is None:
            continue
        reason = _format(chosen["template"], context)
        who = _format(chosen.get("who") or "", context)
        recs.append(
            {
                "account_id": assessment["account_id"],
                "review_date": review,
                "action_id": chosen["id"],
                "title": chosen["title"],
                "who": who,
                "channel": _channel(chosen.get("channel")),
                "reason": reason,
                "confidence": assessment["confidence"],
            }
        )
        statements.append(
            {
                "account_id": assessment["account_id"],
                "review_date": review,
                "kind": "INFERRED",
                "rule_id": chosen["id"],
                "text": inferred_sentence(chosen["id"], reason),
                "citation": chosen["id"],
            }
        )
        action_rows += _action_evidence(assessment["account_id"], review, chosen, evidence.get(assessment["account_id"]) or {}, action_facts)
    insert_many(conn, "recommendations", recs)
    insert_many(conn, "statements", statements)
    insert_many(conn, "decision_evidence", action_rows)


def _evidence_by_account(conn, review: str) -> dict:
    """{account: {"fact:<key>" or "<decision>": [signal ids]}} written by the stage step for this review."""
    out: dict[str, dict[str, list[int]]] = {}
    for row in conn.execute(
        "SELECT account_id, decision, rule_id, signal_id FROM decision_evidence WHERE review_date = ? AND decision IN ('fact', 'stage', 'confidence') ORDER BY evidence_id",
        (review,),
    ):
        key = f"fact:{row['rule_id']}" if row["decision"] == "fact" else row["decision"]
        bucket = out.setdefault(row["account_id"], {}).setdefault(key, [])
        if row["signal_id"] and row["signal_id"] not in bucket:
            bucket.append(row["signal_id"])
    return out


def _action_evidence(account_id: str, review: str, rule: dict, evidence: dict, action_facts: dict) -> list[dict]:
    """The records the chosen playbook rule rests on. The rule itself was chosen above, from the flags."""
    facts = (action_facts.get(rule["match"]) or {}).get("facts") or ["stage"]
    ids: list[int] = []
    for key in facts:
        source = evidence.get("stage" if key == "stage" else "confidence" if key == "confidence" else f"fact:{key}") or []
        for signal_id in source:
            if signal_id not in ids:
                ids.append(signal_id)
    if not ids:
        return [{"account_id": account_id, "review_date": review, "decision": "action", "rule_id": rule["id"], "signal_id": None}]
    return [{"account_id": account_id, "review_date": review, "decision": "action", "rule_id": rule["id"], "signal_id": signal_id} for signal_id in ids]


def _matches(match: str, assessment: dict, flags: dict, account: dict) -> bool:
    stage = assessment["stage"]
    if match == "signed":
        return stage == "Signed Agreement"
    if match == "independence_blocked":
        return bool(flags.get("independence_blocked"))
    if match == "lost":
        return stage == "Lost"
    if match == "conflict_open":
        return bool(flags.get("conflict_open"))
    if match == "proposal_legal":
        return stage == "Proposal / RFP" and bool(flags.get("legal_review"))
    if match == "contracting_delay":
        return bool(flags.get("contracting_delay"))
    if match == "acceptance_open":
        return stage == "Verbal Commitment" and bool(flags.get("acceptance_open"))
    if match == "verbal_warning":
        return stage == "Verbal Commitment" and bool(flags.get("warning_after_verbal"))
    if match == "second_quote_open":
        return stage == "Verbal Commitment" and bool(flags.get("second_quote_open"))
    if match == "verbal":
        return stage == "Verbal Commitment"
    if match == "champion_left_former":
        return account.get("relationship") == "former" and bool(flags.get("champion_left")) and stage == "Target"
    if match == "stalled":
        return stage == "Stalled"
    if match == "no_decider":
        return bool(flags.get("no_decider")) and stage in {"Qualified Lead", "Active Conversation", "Proposal / RFP"}
    if match == "insufficient":
        return assessment["confidence"] == "Insufficient evidence"
    if match == "proposal":
        return stage == "Proposal / RFP"
    if match == "discovery":
        return stage == "Active Conversation"
    if match == "qualified":
        return stage == "Qualified Lead"
    if match == "interested":
        return stage == "Interested"
    if match == "default":
        return True
    return False


def _context(account, assessment, flags, review: str) -> dict:
    loss_sentence = "No reason was recorded." if flags.get("missing_loss_reason") else (flags.get("loss_reason") or "")
    if loss_sentence and not flags.get("missing_loss_reason"):
        loss_sentence = f"Reason: {loss_sentence}."
    return {
        "name": account["account_name"],
        "review": review_label(review),
        "stage_label": stage_label(assessment["stage"]),
        "signed_note": flags.get("signed_note") or "The signed work is on the record.",
        "block_date": long_date(flags.get("block_date")),
        "loss_date": long_date(flags.get("loss_date")),
        "loss_sentence": loss_sentence,
        "conflict_date": long_date(flags.get("conflict_date")),
        "conflict_opened_date": long_date(flags.get("conflict_opened_date") or flags.get("conflict_date")),
        "gc_name": flags.get("gc_name") or "the General Counsel",
        "proposal_date": long_date(flags.get("proposal_date")),
        "legal_date": long_date(flags.get("legal_date")),
        "person": flags.get("person") or "the right person",
        "warning_date": long_date(flags.get("warning_date")),
        "warning_label": flags.get("warning_label") or "A warning",
        "verbal_date": long_date(flags.get("verbal_date")),
        "acceptance_date": long_date(flags.get("acceptance_date")),
        "fee_text": fee_text(flags.get("fee")),
        "left_date": long_date(flags.get("left_date")),
        "quiet_days": flags.get("quiet_days") or "45 or more",
        "qualified_date": long_date(flags.get("qualified_date")),
        "last_meeting_date": long_date(flags.get("last_meeting_date")),
        "insufficient_reason": flags.get("insufficient_reason") or "The evidence is thin.",
    }


def _format(template: str, context: dict) -> str:
    class _Safe(dict):
        def __missing__(self, key):
            return ""

    return template.format_map(_Safe(context)).replace("  ", " ").strip()


def _channel(value) -> str:
    """The channel as written in the playbook. A step with nothing to send has no channel: YAML reads a
    bare None as the word "None", so that word is treated as empty and is never shown."""
    text = str(value or "").strip()
    return "" if text.lower() in {"none", "null"} else text
