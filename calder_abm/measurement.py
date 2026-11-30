"""What happened in the last 30 days, and in the last 330 days (about 11 months)."""

from __future__ import annotations

from calder_abm.db import insert_many
from calder_abm.util import add_days, long_date


def run(conn, review: str) -> None:
    signals = [dict(row) for row in conn.execute("SELECT * FROM signals WHERE account_id IS NOT NULL")]
    by_account: dict[str, list] = {}
    for row in signals:
        by_account.setdefault(row["account_id"], []).append(row)
    accounts = [row["account_id"] for row in conn.execute("SELECT account_id FROM accounts")]
    rows = []
    for account_id in accounts:
        owned = by_account.get(account_id, [])
        for window in (30, 330):
            start = add_days(review, -window)
            chosen = [
                row for row in owned
                if (row.get("occurred_at") or "")[:10] > start
                and (row.get("occurred_at") or "")[:10] <= review
                and (row.get("received_at") or "")[:10] <= review
            ]
            meetings = sum(1 for row in chosen if "meeting" in (row.get("signal_type") or ""))
            signal_word = "signal" if len(chosen) == 1 else "signals"
            meeting_word = "meeting" if meetings == 1 else "meetings"
            summary = (
                f"In the {window} days before {long_date(review)}, "
                f"{len(chosen)} recorded {signal_word} and {meetings} {meeting_word}."
            )
            rows.append(
                {
                    "account_id": account_id,
                    "review_date": review,
                    "window_days": window,
                    "signal_count": len(chosen),
                    "meeting_count": meetings,
                    "summary": summary,
                }
            )
    insert_many(conn, "measurements", rows)
