"""Turn matched records into dated signals."""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.util import dumps, loads

CHECK_MAP = {
    ("acceptance", "opened"): "acceptance_opened",
    ("acceptance", "cleared"): "acceptance_cleared",
    ("acceptance", "held"): "acceptance_held",
    ("conflict", "opened"): "conflict_opened",
    ("conflict", "cleared"): "conflict_cleared",
    ("conflict", "open"): "conflict_open",
    ("independence", "opened"): "independence_opened",
    ("independence", "cleared"): "independence_cleared",
    ("independence", "blocked"): "independence_blocked",
}

EMAIL_MAP = {
    "sent": "outreach_sent",
    "open": "email_open_human",
    "click": "email_click",
    "reply": "email_reply",
    "unsubscribe": "unsubscribe",
    "direct_mail": "direct_mail",
}

PROPOSAL_MAP = {
    "sent": "proposal_sent",
    "shortlist": "shortlist",
    "orals": "orals_held",
    "second_quote_required": "second_quote_required",
    "second_quote_received": "second_quote_received",
}

LOSS_HINTS = {
    "lost": "opportunity_lost",
    "lost_orals": "lost_at_orals",
    "lost_shortlist": "lost_at_shortlist",
}


def run(conn) -> None:
    cfg = load_all()
    model = cfg["signal_by_id"]
    rows = conn.execute(
        """
        SELECT r.*, m.account_id, m.confidence AS match_confidence
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type NOT IN ('note', 'client_reply')
        """
    ).fetchall()
    signals = []
    issues = []
    signal_id = 1
    for row in rows:
        row = dict(row)
        if row["record_type"] == "target_account":
            continue
        attrs = loads(row["attributes_json"])
        built = _types_for(row, attrs)
        unknown_code = _unknown_hint_code(row)
        if unknown_code and not built:
            issues.append(
                {
                    "raw_id": row.get("raw_id"),
                    "record_id": row["record_id"],
                    "issue_code": unknown_code,
                    "severity": "note",
                    "detail": f"The value '{(row.get('signal_hint') or '').strip()}' is not a word the rules know, so no signal was made from this row. If it should count, add it to value_aliases in config/source_mappings.yaml.",
                    "source_file": row["source_file"],
                    "occurred_at": row.get("occurred_at"),
                }
            )
        for signal_type, counts_override in built:
            meta = model.get(signal_type, {})
            counts = 0 if counts_override is False else (1 if meta.get("counts_for_stage") else 0)
            occurred = row.get("occurred_at")
            received = row.get("received_at")
            if signal_type == "champion_left" and not occurred:
                occurred = (attrs.get("left_date") or "2024-11-12")[:10]
                received = received or "2024-11-12"
            summary = _summary(meta.get("known") or signal_type, occurred, attrs)
            signals.append(
                {
                    "signal_id": signal_id,
                    "account_id": row["account_id"],
                    "record_id": row["record_id"],
                    "opportunity_id": row.get("opportunity_id") or None,
                    "signal_type": signal_type,
                    "occurred_at": occurred,
                    "received_at": received,
                    "program_id": row.get("program_id") or None,
                    "person_name": row.get("person_name"),
                    "role": row.get("role"),
                    "match_confidence": row.get("match_confidence") or "unmatched",
                    "counts_for_stage": counts,
                    "source_file": row["source_file"],
                    "summary": summary,
                    "attributes_json": dumps(
                        {
                            "detail": attrs.get("detail") or "",
                            "loss_reason": attrs.get("loss_reason") or "",
                            "crm_stage": attrs.get("crm_stage") or "",
                            "fee": attrs.get("fee") or "",
                            "referrer": attrs.get("referrer") or "",
                        }
                    ),
                }
            )
            if signal_type == "crm_stage_claim" and not (attrs.get("crm_stage") or "").strip():
                issues.append(
                    {
                        "raw_id": row.get("raw_id"),
                        "record_id": row["record_id"],
                        "issue_code": "MISSING_CRM_STAGE",
                        "severity": "note",
                        "detail": "A deal row has no stage. The stage was not filled in.",
                        "source_file": row["source_file"],
                        "occurred_at": row.get("occurred_at"),
                    }
                )
            elif signal_type == "crm_stage_claim" and _unknown_stage_word(row, attrs, cfg):
                # The claim is kept and shown as written, but "the CRM is ahead of the evidence" cannot be
                # checked against a word that is not one of the tool's stage names. Say so; do not guess.
                issues.append(
                    {
                        "raw_id": row.get("raw_id"),
                        "record_id": row["record_id"],
                        "issue_code": "UNKNOWN_DEAL_STAGE",
                        "severity": "note",
                        "detail": f"The value '{(attrs.get('crm_stage') or '').strip()}' is not a stage the rules know, so the CRM's stage could not be compared with the evidence. It is shown as written.",
                        "source_file": row["source_file"],
                        "occurred_at": row.get("occurred_at"),
                    }
                )
            if signal_type in {"opportunity_lost", "lost_at_orals", "lost_at_shortlist"} and not (attrs.get("loss_reason") or "").strip():
                issues.append(
                    {
                        "raw_id": row.get("raw_id"),
                        "record_id": row["record_id"],
                        "issue_code": "MISSING_LOSS_REASON",
                        "severity": "note",
                        "detail": "A loss was recorded without a reason.",
                        "source_file": row["source_file"],
                        "occurred_at": row.get("occurred_at"),
                    }
                )
            signal_id += 1
    insert_many(conn, "signals", signals)
    if issues:
        start = conn.execute("SELECT COALESCE(MAX(issue_id), 0) FROM data_quality_issues").fetchone()[0]
        for offset, issue in enumerate(issues, start=1):
            issue["issue_id"] = start + offset
        insert_many(conn, "data_quality_issues", issues)
    _mark_seen(conn, cfg)


ACTIVITY_HINTS = {"meeting_decider", "discovery_meeting", "meeting_staff", "meeting_cancelled", "meeting_requested", "inbound_inquiry", "verbal_yes"}


def _unknown_stage_word(row: dict, attrs: dict, cfg: dict) -> bool:
    """A deal stage written in words that are not one of the tool's stage names.

    A closed stage that was read as the deal's outcome (won, lost) was understood, so it is not logged.
    """
    word = (attrs.get("crm_stage") or "").strip()
    if not word or word in cfg["stage_by_id"]:
        return False
    hint = (row.get("signal_hint") or "").strip()
    return hint != "signed" and hint not in LOSS_HINTS


def _unknown_hint_code(row: dict) -> str:
    """An activity type or proposal event written in words the rules do not know."""
    hint = (row.get("signal_hint") or "").strip()
    if not hint:
        return ""
    kind = row["record_type"]
    if kind == "activity" and hint not in ACTIVITY_HINTS:
        return "UNKNOWN_ACTIVITY_TYPE"
    if kind == "proposal" and hint not in PROPOSAL_MAP:
        return "UNKNOWN_PROPOSAL_EVENT"
    return ""


def _types_for(row: dict, attrs: dict) -> list[tuple[str, bool | None]]:
    kind = row["record_type"]
    hint = (row.get("signal_hint") or "").strip()
    if kind == "email":
        if hint == "open" and str(attrs.get("is_bot") or "") in {"1", "true", "yes"}:
            return [("email_open_bot", False)]
        mapped = EMAIL_MAP.get(hint)
        return [(mapped, None)] if mapped else []
    if kind == "web":
        out = [("website_visit", None)]
        referrer = (attrs.get("referrer") or "").lower()
        if any(token in referrer for token in ("chatgpt", "perplexity", "gemini", "claude", "copilot", "openai")):
            out.append(("ai_referral_note", False))
        return out
    if kind == "event":
        if hint == "roundtable":
            return [("roundtable_attend", None)]
        if hint == "dinner":
            return [("event_attend", None)]
        return [("event_attend", None)]
    if kind == "ad":
        if hint == "click":
            return [("ad_click", None)]
        return [("ad_impression", None)]
    if kind == "content":
        if hint == "webinar":
            return [("webinar_attend", None)]
        if hint == "mailer":
            return [("direct_mail", None)]
        if hint == "download":
            return [("content_download", None)]
        return []
    if kind == "referral":
        return [("referral_received", None)]
    if kind == "billing":
        return [("billing_history", False)]
    if kind == "activity":
        if hint in ACTIVITY_HINTS:
            return [(hint, None)]
        return []
    if kind == "proposal":
        mapped = PROPOSAL_MAP.get(hint)
        return [(mapped, None)] if mapped else []
    if kind == "opportunity":
        crm = ("crm_stage_claim", False)
        if hint == "signed":
            return [("agreement_signed", None), crm]
        if hint in LOSS_HINTS:
            return [(LOSS_HINTS[hint], None), crm]
        if hint == "crm_claim":
            return [crm]
        return [crm]
    if kind == "context":
        if hint == "job":
            return [("job_posting", False)]
        return [("news_mention", False)]
    if kind == "firm_check":
        mapped = CHECK_MAP.get(((attrs.get("check_type") or "").lower(), (attrs.get("check_status") or "").lower()))
        return [(mapped, None)] if mapped else []
    if kind == "contact" and attrs.get("left_date"):
        return [("champion_left", False)]
    return []


def _summary(template: str, occurred: str | None, attrs: dict) -> str:
    """Fill the record sentence from the row. Leave no {placeholder} word."""
    stage = (attrs.get("crm_stage") or "").strip()
    if "{crm_stage}" in (template or "") and not stage:
        from calder_abm.util import long_date

        return f"The CRM has a deal record on {long_date(occurred)} with no stage."
    return (template or "").replace("{date}", occurred or "").replace("{crm_stage}", stage or "a later stage")


def _mark_seen(conn, cfg) -> None:
    files = set(cfg["signal_model"]["marketing_source_files"])
    seen = {
        ((row["account_id"] or ""), (row["person_name"] or "").lower())
        for row in conn.execute(
            "SELECT account_id, person_name, source_file FROM signals WHERE person_name IS NOT NULL AND person_name != ''"
        )
        if row["source_file"] in files
    }
    contacts = conn.execute("SELECT contact_id, account_id, person_name FROM contacts").fetchall()
    for contact in contacts:
        key = (contact["account_id"] or "", (contact["person_name"] or "").lower())
        if key in seen:
            conn.execute("UPDATE contacts SET seen_by_marketing = 1 WHERE contact_id = ?", (contact["contact_id"],))
