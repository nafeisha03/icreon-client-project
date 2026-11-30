"""Failure modes for the client meeting, filled from the live records."""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.paths import failure_doc_path
from calder_abm.text import fee_text, review_label, stage_label
from calder_abm.util import loads, long_date


def run(conn, review: str) -> list[dict]:
    rows = collect(conn, review)
    payload = []
    for row in rows:
        payload.append(
            {
                "review_date": review,
                "mode_id": row["mode_id"],
                "title": row["title"],
                "account_id": row.get("account_id"),
                "account_name": row.get("account_name"),
                "occurred_at": row.get("occurred_at") or None,
                "detail": row["detail"],
            }
        )
    insert_many(conn, "failure_modes", payload)
    return rows


def write_doc(conn, review: str) -> None:
    rows = [dict(row) for row in conn.execute("SELECT * FROM failure_modes WHERE review_date = ? ORDER BY failure_id", (review,))]
    lines = [
        "# Failure modes",
        "",
        f"These examples are taken from the synthetic records as of {long_date(review)}.",
        "Names and dates come from those records. If the generator changes, this page changes with it.",
        "",
        "This is the list for the client meeting. It is not a forecast.",
        "",
    ]
    current = None
    for row in rows:
        if row["title"] != current:
            current = row["title"]
            lines.append(f"## {current}")
            lines.append("")
        lines.append(row["detail"])
        lines.append("")
    path = failure_doc_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).strip() + "\n")


def collect(conn, review: str) -> list[dict]:
    cfg = load_all()
    accounts = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM accounts")}
    assessments = {
        row["account_id"]: dict(row)
        for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))
    }
    signals = [dict(row) for row in conn.execute("SELECT * FROM signals")]
    by_account: dict[str, list] = {}
    for row in signals:
        if not row["account_id"]:
            continue
        if _visible(row, review):
            by_account.setdefault(row["account_id"], []).append(row)
    contacts = [dict(row) for row in conn.execute("SELECT * FROM contacts")]
    found = []
    for mode in cfg["failure_modes"]["modes"]:
        examples = _examples(mode, accounts, assessments, by_account, contacts, review)
        if not examples:
            found.append(
                {
                    "mode_id": mode["id"],
                    "title": mode["title"],
                    "account_id": None,
                    "account_name": None,
                    "occurred_at": None,
                    "detail": f"Nothing in the record matches this as of {long_date(review)}.",
                }
            )
            continue
        found.extend(_prefer_named(examples)[:3])
    return found


def _examples(mode, accounts, assessments, by_account, contacts, review) -> list[dict]:
    kind = mode["kind"]
    hits = []
    if kind == "signal":
        for account_id, rows in by_account.items():
            matched = [row for row in rows if row["signal_type"] == mode["signal"]]
            if not matched:
                continue
            row = sorted(matched, key=lambda item: item.get("occurred_at") or "")[0]
            hits.append(_fill(mode, accounts[account_id], assessments.get(account_id), rows, review, row))
    elif kind == "both_signals":
        needed = set(mode["signals"])
        for account_id, rows in by_account.items():
            types = {row["signal_type"] for row in rows}
            if not needed.issubset(types):
                continue
            referral = min((row.get("occurred_at") or "") for row in rows if row["signal_type"] == "referral_received")
            rfp = min(row for row in rows if row["signal_type"] == "rfp_received")
            hits.append(_fill(mode, accounts[account_id], assessments.get(account_id), rows, review, rfp, referral_date=referral))
    elif kind == "flag":
        for account_id, assessment in assessments.items():
            flags = loads(assessment["flags_json"])
            if not flags.get(mode["flag"]):
                continue
            hits.append(_fill(mode, accounts[account_id], assessment, by_account.get(account_id, []), review, None))
    elif kind == "dark_gc":
        for contact in contacts:
            role = (contact.get("role") or "").lower()
            if "general counsel" not in role or contact.get("seen_by_marketing"):
                continue
            assessment = assessments.get(contact["account_id"])
            if not assessment or assessment["stage"] not in {"Proposal / RFP", "Verbal Commitment", "Signed Agreement", "Active Conversation"}:
                continue
            hits.append(
                _fill(
                    mode,
                    accounts[contact["account_id"]],
                    assessment,
                    by_account.get(contact["account_id"], []),
                    review,
                    None,
                    person=contact["person_name"],
                )
            )
    return _prefer_named(hits)


# Named stories the client meeting should see first, when they match.
NAMED = {
    "ABC Corp",
    "Ivenbrook Energy",
    "Alcott Insurance",
    "Pellam Industries",
    "Hart & Voss Logistics",
    "Sable Harbor Bank",
    "Quarry Health System",
    "Redcedar Municipal",
    "Brightspan Utilities",
    "Marrow Street Holdings",
    "Oldwick Mutual",
    "Lantern & Coe",
    "Fenwick Goods",
    "Greycote Mutual",
    "Vesper Analytics",
    "Ostler Packaging",
    "Drumlin Foods",
}


def _prefer_named(hits: list[dict]) -> list[dict]:
    hits.sort(key=lambda item: (0 if item.get("account_name") in NAMED else 1, item.get("occurred_at") or "9999", item.get("account_name") or ""))
    return hits


def _fill(mode, account, assessment, rows, review, signal, referral_date=None, person=None) -> dict:
    flags = loads(assessment["flags_json"]) if assessment else {}
    attrs = loads(signal["attributes_json"]) if signal else {}
    detail_bits = attrs.get("detail") or flags.get("loss_reason") or ""
    context = {
        "name": account["account_name"],
        "date": long_date((signal or {}).get("occurred_at") or flags.get("warning_date") or flags.get("block_date") or flags.get("left_date") or review),
        "conflict_opened_date": long_date(flags.get("conflict_opened_date") or flags.get("conflict_date")),
        "review": long_date(review),
        "detail": detail_bits,
        "verbal_date": long_date(flags.get("verbal_date")),
        "fee_text": fee_text(flags.get("fee")),
        "quiet_days": flags.get("quiet_days") or "45 or more",
        "stage_label": stage_label(assessment["stage"]) if assessment else "",
        "warning_label": flags.get("warning_label") or "A warning",
        "warning_date": long_date(flags.get("warning_date")),
        "referral_date": long_date(referral_date),
        "signed_note": flags.get("signed_note") or "",
        "person": person or flags.get("gc_name") or "A general counsel",
    }
    text = mode["template"].format_map(_Safe(context))
    return {
        "mode_id": mode["id"],
        "title": mode["title"],
        "account_id": account["account_id"],
        "account_name": account["account_name"],
        "occurred_at": (signal or {}).get("occurred_at") or flags.get("warning_date") or flags.get("block_date") or None,
        "detail": " ".join(text.split()),
    }


def _visible(row, review: str) -> bool:
    occurred = (row.get("occurred_at") or "")[:10]
    received = (row.get("received_at") or "")[:10]
    return bool(occurred and received and occurred <= review and received <= review)


class _Safe(dict):
    def __missing__(self, key):
        return ""
