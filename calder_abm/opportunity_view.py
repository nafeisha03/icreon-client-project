"""What an opportunity showed on a review date.

A row counts only when it had happened and had arrived. A fee from a later
row is not shown early. A missing fee stays missing.
"""

from __future__ import annotations

import sqlite3

from calder_abm.util import loads


def optional_fee(value) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none"}:
        return None
    try:
        number = int(float(text))
    except (TypeError, ValueError, OverflowError):
        return None
    if number <= 0:
        return None
    return number


def visible_revisions(revisions: list[dict], review: str) -> list[dict]:
    kept = []
    for row in revisions:
        occurred = (row.get("occurred_at") or "")[:10]
        received = (row.get("received_at") or "")[:10]
        if occurred and received and occurred <= review and received <= review:
            kept.append(row)
    kept.sort(key=lambda row: (row.get("occurred_at") or "", row.get("received_at") or "", int(row.get("record_id") or 0)))
    return kept


def fee_as_of(revisions: list[dict], review: str) -> int | None:
    fee = None
    for row in visible_revisions(revisions, review):
        amount = row.get("fee")
        if not isinstance(amount, int):
            amount = optional_fee(amount)
        if amount:
            fee = amount
    return fee


def load_revisions(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in conn.execute(
        """
        SELECT r.record_id, r.opportunity_id, r.occurred_at, r.received_at, r.attributes_json
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'opportunity'
          AND m.confidence = 'confident'
          AND r.opportunity_id IS NOT NULL
          AND r.opportunity_id != ''
        """
    ):
        attrs = loads(row["attributes_json"])
        grouped.setdefault(row["opportunity_id"], []).append(
            {
                "record_id": row["record_id"],
                "occurred_at": (row["occurred_at"] or "")[:10],
                "received_at": (row["received_at"] or "")[:10],
                "fee": optional_fee(attrs.get("fee")),
            }
        )
    return grouped


def lines_for(conn: sqlite3.Connection, account_id: str, review: str) -> list[dict]:
    """Opportunities whose records had arrived by the review date."""
    revisions = load_revisions(conn)
    lines = []
    for row in conn.execute(
        "SELECT * FROM opportunities WHERE account_id = ? ORDER BY opportunity_name",
        (account_id,),
    ):
        history = revisions.get(row["opportunity_id"], [])
        if not visible_revisions(history, review):
            continue
        lines.append(
            {
                "opportunity_id": row["opportunity_id"],
                "name": row["opportunity_name"],
                "contract_type": row["contract_type"] or "",
                "fee": fee_as_of(history, review),
            }
        )
    return lines


def people_first_known(conn: sqlite3.Connection, account_id: str | None = None) -> dict[tuple[str, str], str]:
    """(account id, lower-case name) -> the first day a record naming that person had happened and had arrived.

    The contact list has no dates. This is what lets a page for an earlier review date leave out a person
    who only shows up in the records later. A person with no dated record is not in the result.
    """
    sql = """
        SELECT account_id, lower(person_name) AS person,
               MIN(MAX(substr(occurred_at, 1, 10), substr(received_at, 1, 10))) AS first_known
        FROM signals
        WHERE account_id IS NOT NULL AND person_name IS NOT NULL AND person_name != ''
          AND occurred_at IS NOT NULL AND occurred_at != '' AND received_at IS NOT NULL AND received_at != ''
    """
    args: tuple = ()
    if account_id:
        sql += " AND account_id = ?"
        args = (account_id,)
    sql += " GROUP BY account_id, lower(person_name)"
    return {(row["account_id"], row["person"]): row["first_known"] for row in conn.execute(sql, args)}
