"""Attention tiers, checked in order."""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.text import inferred_sentence
from calder_abm.util import loads


def run(conn, review: str) -> None:
    cfg = load_all()
    order = cfg["action_playbook"]["attention_order"]
    text_for = {row["label"]: row["text"] for row in order}
    id_for = {row["label"]: row["id"] for row in order}
    accounts = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM accounts")}
    assessments = [dict(row) for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))]
    statements = []
    for assessment in assessments:
        account = accounts[assessment["account_id"]]
        flags = loads(assessment["flags_json"])
        label = _tier(assessment, flags, account)
        conn.execute(
            "UPDATE account_assessments SET attention = ? WHERE assessment_id = ?",
            (label, assessment["assessment_id"]),
        )
        rule_id = id_for.get(label, "ATT-NURTURE")
        sentence = inferred_sentence(rule_id, text_for.get(label, label))
        statements.append(
            {
                "account_id": assessment["account_id"],
                "review_date": review,
                "kind": "INFERRED",
                "rule_id": rule_id,
                "text": sentence,
                "citation": rule_id,
            }
        )
    insert_many(conn, "statements", statements)


def _tier(assessment: dict, flags: dict, account: dict) -> str:
    stage = assessment["stage"]
    confidence = assessment["confidence"]
    trend = assessment["trend"]
    if stage == "Signed Agreement":
        return "Won"
    find_out = False
    if confidence == "Insufficient evidence" and stage not in {"Lost", "Signed Agreement"}:
        find_out = True
    if confidence == "Low" and stage in {"Qualified Lead", "Active Conversation", "Proposal / RFP", "Verbal Commitment"}:
        find_out = True
    if flags.get("no_decider") and stage in {"Qualified Lead", "Active Conversation", "Proposal / RFP"}:
        find_out = True
    if flags.get("conflict_open"):
        find_out = True
    if account.get("relationship") == "former" and flags.get("champion_left") and stage == "Target":
        find_out = True
    if find_out:
        return "Find out"
    if stage in {"Proposal / RFP", "Verbal Commitment"} and confidence in {"High", "Medium"}:
        return "Act now"
    if stage in {"Qualified Lead", "Active Conversation", "Interested"} and trend == "Progressing" and confidence in {"High", "Medium"}:
        return "Push"
    if stage in {"Lost", "Stalled"} or flags.get("independence_blocked"):
        return "Reduce spend"
    return "Nurture"
