"""Turn raw rows into standard records and log every problem."""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.util import dumps, is_blank, loads, norm_name, parse_date

COLUMN_FIELDS = {
    "account_name",
    "domain",
    "email",
    "person_name",
    "role",
    "program_id",
    "signal_hint",
    "opportunity_id",
    "occurred_at",
    "received_at",
}


def run(conn) -> None:
    cfg = load_all()
    mappings = cfg["source_mappings"]["files"]
    canonical = {item.lower() for item in mappings.get("canonical_relationship") or []}
    value_aliases = ((cfg["source_mappings"].get("intake") or {}).get("value_aliases") or {})
    raw_rows = conn.execute("SELECT * FROM raw_records ORDER BY raw_id").fetchall()
    records = []
    issues = []
    seen = {}
    record_id = 1
    for raw in raw_rows:
        spec = mappings.get(raw["source_file"])
        payload = loads(raw["payload_json"])
        if spec is None:
            issues.append(_issue(raw, None, "UNKNOWN_FILE", "This file has no column map."))
            continue
        mapped = {}
        for source_col, logical in spec.get("columns", {}).items():
            mapped[logical] = (payload.get(source_col) or "").strip()
        if mapped.get("signal_hint"):
            mapped["signal_hint"] = _alias_value(value_aliases.get(raw["source_file"]) or {}, mapped["signal_hint"])
        elif spec["record_type"] == "opportunity" and mapped.get("crm_stage"):
            # An export with a stage column only: a closed stage (won or lost) is the deal's outcome, the same
            # convention as the demonstration file. Any other stage stays a claim and makes no outcome signal.
            outcome = _alias_value(value_aliases.get(raw["source_file"]) or {}, mapped["crm_stage"])
            if outcome in {"signed", "lost", "lost_orals", "lost_shortlist"}:
                mapped["signal_hint"] = outcome
        occurred = parse_date(mapped.get("occurred_at"))
        received = parse_date(mapped.get("received_at")) or occurred
        needs_date = spec["record_type"] not in {"target_account", "contact"}
        if needs_date and occurred is None:
            issues.append(_issue(raw, None, "MISSING_DATE", "This row has no usable date, so it was not used."))
            continue
        attributes = {key: value for key, value in mapped.items() if key not in COLUMN_FIELDS and value != ""}
        is_bot = _bot(attributes)
        if is_bot:
            attributes["is_bot"] = "1"
            issues.append(_issue(raw, None, "BOT_OPEN", "This email open came from a mail app or a bot. It is not interest."))
        if spec["record_type"] == "target_account":
            for field, label in (
                ("annual_revenue", "Annual revenue"),
                ("employee_count", "Employee count"),
                ("geography", "Location"),
                ("tech_budget", "Technology budget"),
                ("company_size", "Company size"),
            ):
                if is_blank(mapped.get(field)):
                    issues.append(
                        _issue(
                            raw,
                            None,
                            "MISSING_PROFILE",
                            f"{label} is blank on the target list. The company is kept.",
                        )
                    )
            raw_status = mapped.get("relationship_raw", "")
            if raw_status not in {"Current", "Former", "New"}:
                issues.append(
                    _issue(
                        raw,
                        None,
                        "NONSTANDARD_STATUS",
                        f"Client status was written as '{raw_status or 'blank'}' and was mapped, not guessed.",
                    )
                )
        if spec["record_type"] == "event" and occurred and received and received > occurred:
            from calder_abm.util import days_between

            if days_between(occurred, received) >= 5:
                issues.append(
                    _issue(
                        raw,
                        None,
                        "LATE_EVENT_LIST",
                        f"The event list arrived on {received}, {days_between(occurred, received)} days after {occurred}.",
                        occurred,
                    )
                )
        if spec["record_type"] == "web" and is_blank(mapped.get("account_name")) and is_blank(mapped.get("domain")):
            issues.append(_issue(raw, None, "UNKNOWN_COMPANY_WEB", "This website visit has no company name. That is normal for web data."))
        key = (
            raw["source_file"],
            mapped.get("signal_hint", ""),
            norm_name(mapped.get("account_name")),
            (mapped.get("person_name") or "").lower(),
            occurred or "",
            mapped.get("program_id", ""),
            mapped.get("opportunity_id", ""),
            mapped.get("email", "").lower(),
            attributes.get("check_type") or "",
            attributes.get("check_status") or "",
            (attributes.get("note_body") or attributes.get("reply_body") or "")[:120],
            # a second stage or a second fee for the same deal on the same day is a change, not a copy
            attributes.get("crm_stage") or "",
            attributes.get("fee") or "",
        )
        if spec["record_type"] not in {"target_account", "contact"} and key in seen and key[2]:
            issues.append(_issue(raw, None, "DUPLICATE_ROW", "This row repeats an earlier row. The extra copy was not used."))
            continue
        if spec["record_type"] not in {"target_account", "contact"}:
            seen[key] = record_id
        records.append(
            {
                "record_id": record_id,
                "raw_id": raw["raw_id"],
                "source_file": raw["source_file"],
                "record_type": spec["record_type"],
                "occurred_at": occurred,
                "received_at": received,
                "account_name": mapped.get("account_name") or None,
                "domain": (mapped.get("domain") or "").lower() or None,
                "email": (mapped.get("email") or "").lower() or None,
                "person_name": mapped.get("person_name") or None,
                "role": mapped.get("role") or None,
                "program_id": mapped.get("program_id") or None,
                "signal_hint": mapped.get("signal_hint") or None,
                "opportunity_id": mapped.get("opportunity_id") or None,
                "attributes_json": dumps(attributes),
            }
        )
        record_id += 1
    insert_many(conn, "records", records)
    insert_many(conn, "data_quality_issues", issues)


def _bot(attributes: dict) -> bool:
    flag = str(attributes.get("is_bot") or "").lower()
    agent = str(attributes.get("user_agent") or "").lower()
    if flag in {"1", "true", "yes", "y"}:
        return True
    tokens = ("googleimageproxy", "mailapp", "bot", "prefetch")
    return any(token in agent for token in tokens)


def _norm_value(text: str) -> str:
    return " ".join(str(text or "").lower().replace("_", " ").replace("-", " ").replace("/", " ").split())


def _alias_value(aliases: dict, value: str) -> str:
    """A known export word becomes the word the rules use. Anything else is returned as written."""
    if not aliases:
        return value
    table = {_norm_value(k): v for k, v in aliases.items()}
    canonical = set(aliases.values())
    if value in canonical:
        return value
    return table.get(_norm_value(value), value)


def _issue(raw, record_id, code, detail, occurred=None) -> dict:
    return {
        "raw_id": raw["raw_id"],
        "record_id": record_id,
        "issue_code": code,
        "severity": "note",
        "detail": detail,
        "source_file": raw["source_file"],
        "occurred_at": occurred,
    }
