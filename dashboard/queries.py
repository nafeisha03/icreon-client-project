"""Read the local database. No network calls."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from calder_abm.db import connect
from calder_abm.text import stage_label


def open_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    return conn


def reviews(conn) -> list[str]:
    rows = [row["review_date"] for row in conn.execute("SELECT DISTINCT review_date FROM account_assessments ORDER BY review_date")]
    return rows


def pipeline_rows(conn, review: str) -> list[dict]:
    rows = []
    for row in conn.execute(
        """
        SELECT a.account_id, a.account_name, a.tier, a.relationship, a.on_target_list,
               a.industry, a.annual_revenue, a.employee_count, a.geography, a.tech_budget, a.company_size, a.owner,
               s.stage, s.trend, s.confidence, s.attention, s.land_expand_note,
               s.priority_score, s.priority_band, s.icp_fit, s.priority_json,
               r.action_id, r.title, r.who, r.channel, r.reason
        FROM account_assessments s
        JOIN accounts a ON a.account_id = s.account_id
        LEFT JOIN recommendations r ON r.account_id = s.account_id AND r.review_date = s.review_date
        WHERE s.review_date = ?
        ORDER BY a.account_name
        """,
        (review,),
    ):
        item = dict(row)
        item["label"] = stage_label(item["stage"])
        rows.append(item)
    return rows


def statements(conn, account_id: str, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT kind, rule_id, text, citation FROM statements WHERE account_id = ? AND review_date = ? ORDER BY statement_id",
        (account_id, review),
    )]


def measurements(conn, account_id: str, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT window_days, signal_count, meeting_count, summary FROM measurements WHERE account_id = ? AND review_date = ? ORDER BY window_days",
        (account_id, review),
    )]


def contacts(conn, account_id: str, review: str | None = None) -> list[dict]:
    """The people on the contact list. With a review date, a person whose first dated record is later than
    that date is left out: the contact list itself carries no dates, so a person with no dated record stays."""
    from calder_abm.opportunity_view import people_first_known

    rows = [dict(row) for row in conn.execute("SELECT * FROM contacts WHERE account_id = ? ORDER BY person_name", (account_id,))]
    if not review:
        return rows
    first = people_first_known(conn, account_id)
    return [row for row in rows if (first.get((account_id, (row["person_name"] or "").lower())) or "") <= review]


def newer_records(conn, account_id: str) -> int:
    """How many of this company's records are dated, or arrived, after the last review date. No page counts
    them: every page answers for one review date. The Account page says so on the last date, so a company
    is not read as quiet when newer records are on file."""
    last = conn.execute("SELECT MAX(review_date) FROM account_assessments").fetchone()[0]
    if not last:
        return 0
    return conn.execute(
        """
        SELECT COUNT(*) FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE m.account_id = ? AND r.record_type NOT IN ('target_account', 'contact')
          AND (substr(r.occurred_at, 1, 10) > ? OR substr(COALESCE(r.received_at, r.occurred_at), 1, 10) > ?)
        """,
        (account_id, last, last),
    ).fetchone()[0]


def new_records(conn, account_ids: list[str], after: str | None, review: str) -> list[dict]:
    """How many records about these companies happened after one review date and had arrived by the next,
    by the file they came from. With no earlier date, everything that had arrived by the review date."""
    if not account_ids:
        return []
    marks = ", ".join("?" for _ in account_ids)
    rows = conn.execute(
        f"""
        SELECT source_file, COUNT(*) AS n, MAX(substr(occurred_at, 1, 10)) AS newest
        FROM signals
        WHERE account_id IN ({marks})
          AND occurred_at IS NOT NULL AND occurred_at != '' AND received_at IS NOT NULL AND received_at != ''
          AND substr(occurred_at, 1, 10) <= ? AND substr(received_at, 1, 10) <= ?
          AND substr(occurred_at, 1, 10) > ?
        GROUP BY source_file
        ORDER BY n DESC, source_file
        """,
        (*account_ids, review, review, after or ""),
    )
    return [dict(row) for row in rows]


def day_by_day(conn, account_ids: list[str], review: str, look_back_days: int = 30, days_shown: int = 7) -> list[dict]:
    """The records about these companies, by the day they arrived: the newest days_shown days that have
    records, looking back look_back_days from the review date. A record is listed only when it had happened
    and had arrived by the review date. Newest day first; within a day by company, then in file order.

    [{"day", "records": [{"account_id", "account_name", "record_id", "kind", "happened", "arrived", "person",
      "role", "said": [the rules' own sentence for each signal the record made], "types": [signal types],
      "file", "row", "reference", "fields": {the row as it is in the file}}]}]
    Nothing is judged or ordered by importance here.
    """
    import json
    from datetime import date, timedelta

    if not account_ids:
        return []
    first = (date.fromisoformat(review) - timedelta(days=int(look_back_days))).isoformat()
    marks = ", ".join("?" for _ in account_ids)
    rows = conn.execute(
        f"""
        SELECT r.record_id, r.record_type, r.source_file, substr(r.occurred_at, 1, 10) AS happened,
               substr(COALESCE(NULLIF(r.received_at, ''), r.occurred_at), 1, 10) AS arrived,
               r.person_name, r.role, r.opportunity_id, r.attributes_json,
               m.account_id, a.account_name, rr.source_row, rr.payload_json
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        JOIN accounts a ON a.account_id = m.account_id
        LEFT JOIN raw_records rr ON rr.raw_id = r.raw_id
        WHERE m.account_id IN ({marks})
          AND r.record_type NOT IN ('target_account', 'contact')
          AND r.occurred_at IS NOT NULL AND r.occurred_at != ''
          AND substr(r.occurred_at, 1, 10) <= ?
          AND substr(COALESCE(NULLIF(r.received_at, ''), r.occurred_at), 1, 10) <= ?
          AND substr(COALESCE(NULLIF(r.received_at, ''), r.occurred_at), 1, 10) > ?
        ORDER BY arrived DESC, a.account_name, r.record_id
        """,
        (*account_ids, review, review, first),
    ).fetchall()
    if not rows:
        return []
    days = list(dict.fromkeys(row["arrived"] for row in rows))[: int(days_shown)]
    rows = [row for row in rows if row["arrived"] in days]
    said: dict[int, list[tuple[str, str]]] = {}
    ids = sorted({row["record_id"] for row in rows})
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for item in conn.execute(
            f"SELECT record_id, signal_type, summary FROM signals WHERE record_id IN ({', '.join('?' for _ in chunk)}) ORDER BY signal_id",
            chunk,
        ):
            pair = (item["signal_type"], item["summary"] or "")
            if pair not in said.setdefault(item["record_id"], []):
                said[item["record_id"]].append(pair)
    out: dict[str, list[dict]] = {day: [] for day in days}
    for row in rows:
        try:
            fields = json.loads(row["payload_json"] or "{}")
            attrs = json.loads(row["attributes_json"] or "{}")
        except ValueError:
            fields, attrs = {}, {}
        pairs = said.get(row["record_id"]) or []
        out[row["arrived"]].append({
            "account_id": row["account_id"],
            "account_name": row["account_name"],
            "record_id": row["record_id"],
            "kind": row["source_file"],
            "happened": row["happened"],
            "arrived": row["arrived"],
            "person": row["person_name"] or "",
            "role": row["role"] or "",
            "said": [text for _kind, text in pairs if text],
            "types": [kind for kind, _text in pairs],
            "file": row["source_file"],
            "row": row["source_row"],
            "reference": attrs.get("source_id") or row["opportunity_id"] or fields.get("contact_id") or fields.get("opportunity_id") or "",
            "fields": {name: str(value) for name, value in fields.items() if str(value or "").strip()},
        })
    return [{"day": day, "records": out[day]} for day in days]


def opportunities(conn, account_id: str) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT * FROM opportunities WHERE account_id = ?", (account_id,))]


def timeline(conn, account_id: str, review: str) -> list[dict]:
    from calder_abm.util import loads

    rows = conn.execute(
        """
        SELECT occurred_at, summary, match_confidence, source_file, attributes_json
        FROM signals
        WHERE account_id = ? AND occurred_at <= ? AND received_at <= ?
        ORDER BY occurred_at
        """,
        (account_id, review, review),
    )
    items = []
    for row in rows:
        item = dict(row)
        item["read_by"] = (loads(item.pop("attributes_json") or "{}") or {}).get("read_by") or ""
        items.append(item)
    return items


def summary(conn, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT kind, text FROM executive_summary WHERE review_date = ? ORDER BY summary_id",
        (review,),
    )]


def marketing_measures(conn, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        """
        SELECT scope, window_days, measure_key, label, value_num, value_text, kind, detail
        FROM marketing_measures
        WHERE review_date = ?
        ORDER BY measure_id
        """,
        (review,),
    )]


def marketing(conn, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        """
        SELECT p.program_id, p.program_name, p.spend, b.evidence_level, b.verdict, b.text
        FROM budget_recommendations b
        JOIN programs p ON p.program_id = b.program_id
        WHERE b.review_date = ?
        ORDER BY p.program_name
        """,
        (review,),
    )]


def credit_notice(conn, review: str) -> str:
    row = conn.execute(
        "SELECT text FROM executive_summary WHERE review_date = ? AND item_key = 'credit'",
        (review,),
    ).fetchone()
    return row["text"] if row else ""


def failures(conn, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT title, account_name, occurred_at, detail FROM failure_modes WHERE review_date = ? ORDER BY failure_id",
        (review,),
    )]


def quality(conn) -> tuple[list[dict], list[dict]]:
    counts = [dict(row) for row in conn.execute(
        "SELECT issue_code, COUNT(*) AS n FROM data_quality_issues GROUP BY issue_code ORDER BY n DESC"
    )]
    samples = [dict(row) for row in conn.execute(
        "SELECT issue_code, detail, source_file FROM data_quality_issues ORDER BY issue_id LIMIT 30"
    )]
    return counts, samples


def ai_draft(conn, account_id: str, review: str) -> dict:
    from calder_abm.ai_adviser import drafts_for_review

    return drafts_for_review(conn, review).get(account_id) or {}


def trace(conn, account_id: str, review: str) -> dict:
    from calder_abm.trace import build

    return build(conn, account_id, review)


def signals_for(conn, account_id: str, review: str) -> list[dict]:
    """Every record that had happened and arrived by the review date, oldest first, for the time line."""
    from calder_abm.util import loads

    items = []
    for row in conn.execute(
        """
        SELECT signal_id, record_id, occurred_at, received_at, summary, match_confidence, counts_for_stage, source_file, attributes_json
        FROM signals
        WHERE account_id = ? AND occurred_at <= ? AND received_at <= ?
        ORDER BY occurred_at, signal_id
        """,
        (account_id, review, review),
    ):
        item = dict(row)
        item["read_by"] = (loads(item.pop("attributes_json") or "{}") or {}).get("read_by") or ""
        items.append(item)
    return items


def stage_history(conn, account_id: str, review: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT occurred_at, stage, rule_id FROM stage_history WHERE account_id = ? AND review_date = ? ORDER BY occurred_at",
        (account_id, review),
    )]


def stage_counts_by_review(conn) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT review_date, stage, COUNT(*) AS n FROM account_assessments GROUP BY review_date, stage ORDER BY review_date"
    )]


def stages_between(conn, after: str, review: str) -> dict[str, dict[str, str]]:
    """The stage of every company on each review date after `after`, up to `review`: {date: {account_id: stage}}."""
    out: dict[str, dict[str, str]] = {}
    for row in conn.execute(
        "SELECT review_date, account_id, stage FROM account_assessments WHERE review_date > ? AND review_date <= ?",
        (after, review),
    ):
        out.setdefault(row["review_date"], {})[row["account_id"]] = row["stage"]
    return out


def program_progress(conn, review: str) -> dict[str, dict]:
    """For each program, the count its verdict sentence quotes: of the companies it touched, how many moved
    forward. {program_id: {"touched": n, "moved": n}}. Read from the stored comparison; nothing is worked out."""
    return {
        row["program_id"]: {"touched": row["touched_total"], "moved": row["touched_outcome"]}
        for row in conn.execute(
            "SELECT program_id, touched_outcome, touched_total FROM outcome_comparisons WHERE review_date = ? AND comparison = 'progressed'",
            (review,),
        )
    }


def program_touches(conn, program_id: str, review: str, window: int | None = None) -> list[dict]:
    """Companies a program touched, counted the way the marketing measures count them: a recorded signal
    for the program that had happened and arrived by the review date (and, with a window, happened in it)."""
    from calder_abm.util import add_days

    rows = conn.execute(
        """
        SELECT a.account_name, s.stage, MIN(g.occurred_at) AS first_touch, MAX(g.occurred_at) AS last_touch, COUNT(*) AS touches
        FROM signals g
        JOIN accounts a ON a.account_id = g.account_id
        LEFT JOIN account_assessments s ON s.account_id = g.account_id AND s.review_date = ?
        WHERE g.program_id = ? AND g.occurred_at != '' AND g.received_at != ''
          AND substr(g.occurred_at, 1, 10) <= ? AND substr(g.received_at, 1, 10) <= ?
          AND (? IS NULL OR substr(g.occurred_at, 1, 10) > ?)
        GROUP BY g.account_id
        ORDER BY last_touch DESC, a.account_name
        """,
        (review, program_id, review, review, window, add_days(review, -window) if window else ""),
    )
    return [dict(row) for row in rows]


def account_tones(conn, review: str) -> dict[str, dict]:
    """Each company's tone reading on a review date. Empty for a database built before the tone reader."""
    try:
        rows = conn.execute("SELECT * FROM account_tone WHERE review_date = ?", (review,)).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {row["account_id"]: dict(row) for row in rows}


def tone_texts(conn, account_id: str, review: str, window_days: int) -> list[dict]:
    """The texts behind a company's tone: happened and arrived by the review date, inside the window, newest first."""
    from calder_abm.util import add_days, loads

    try:
        rows = conn.execute(
            """
            SELECT * FROM tone_readings
            WHERE account_id = ? AND substr(occurred_at, 1, 10) <= ? AND substr(received_at, 1, 10) <= ?
              AND substr(occurred_at, 1, 10) > ?
            ORDER BY occurred_at DESC, reading_id DESC
            """,
            (account_id, review, review, add_days(review, -window_days)),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for row in rows:
        item = dict(row)
        item["positive"] = loads(item.pop("positive_words") or "[]") or []
        item["negative"] = loads(item.pop("negative_words") or "[]") or []
        out.append(item)
    return out
