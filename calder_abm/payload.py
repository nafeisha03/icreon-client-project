"""One JSON snapshot for the offline partner view."""

from __future__ import annotations

import json
import sqlite3

from calder_abm.ai_adviser import drafts_for_review
from calder_abm.ai_adviser import quality_line as draft_quality_line
from calder_abm.ai_adviser import status_line as draft_status_line
from calder_abm.ai_reader import quality_line, status_line
from calder_abm.trace import describe_records, rule_texts, traces_for_review
from calder_abm.config_loader import load_all
from calder_abm.opportunity_view import load_revisions, people_first_known
from calder_abm.text import COPY, stage_guide_line, stage_guide_number, stage_label
from calder_abm.util import loads


def build(conn: sqlite3.Connection) -> dict:
    from calder_abm.db import build_reviews

    cfg = load_all()
    reviews = build_reviews(conn, cfg)
    accounts = [dict(row) for row in conn.execute("SELECT * FROM accounts ORDER BY account_name")]
    programs = {row["program_id"]: dict(row) for row in conn.execute("SELECT * FROM programs")}
    contacts = _group(conn, "SELECT * FROM contacts", "account_id")
    first_known = people_first_known(conn)
    opportunities = _group(conn, "SELECT * FROM opportunities", "account_id")
    revisions = load_revisions(conn)
    signals = _group(
        conn,
        """
        SELECT account_id, occurred_at, received_at, signal_type, summary, match_confidence,
               program_id, person_name, role, source_file, counts_for_stage, attributes_json
        FROM signals WHERE account_id IS NOT NULL
        ORDER BY occurred_at, signal_id
        """,
        "account_id",
    )
    statements = _group(conn, "SELECT account_id, review_date, kind, rule_id, text, citation FROM statements", "account_id")
    measurements = _group(
        conn,
        "SELECT account_id, review_date, window_days, signal_count, meeting_count, summary FROM measurements",
        "account_id",
    )
    history = _group(
        conn,
        "SELECT account_id, review_date, occurred_at, stage, rule_id FROM stage_history ORDER BY occurred_at",
        "account_id",
    )
    details = {}
    for account in accounts:
        account_id = account["account_id"]
        details[account_id] = {
            "contacts": [
                _contact(row, first_known.get((account_id, (row["person_name"] or "").lower())) or "")
                for row in contacts.get(account_id, [])
            ],
            "opportunities": [_opp(row, revisions.get(row["opportunity_id"], [])) for row in opportunities.get(account_id, [])],
            "signals": [_signal(row) for row in signals.get(account_id, [])],
            "statements": _by_review(statements.get(account_id, []), lambda row: {"kind": row["kind"], "rule_id": row["rule_id"], "text": row["text"], "citation": row["citation"]}),
            "measurements": _by_review(measurements.get(account_id, []), lambda row: {"window_days": row["window_days"], "signal_count": row["signal_count"], "meeting_count": row["meeting_count"], "summary": row["summary"]}),
            "history": _by_review(history.get(account_id, []), lambda row: {"occurred_at": row["occurred_at"], "stage": row["stage"], "label": stage_label(row["stage"]), "rule_id": row["rule_id"]}),
        }
    by_review = {}
    cited_ids: set[int] = set()
    for review in reviews:
        rows = []
        traces, cited = traces_for_review(conn, review, cfg)
        cited_ids |= cited
        assessments = {
            row["account_id"]: dict(row)
            for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))
        }
        recs = {
            row["account_id"]: dict(row)
            for row in conn.execute("SELECT * FROM recommendations WHERE review_date = ?", (review,))
        }
        drafts = drafts_for_review(conn, review)
        for account in accounts:
            assessment = assessments.get(account["account_id"])
            if not assessment:
                continue
            rec = recs.get(account["account_id"], {})
            rows.append(
                {
                    "account_id": account["account_id"],
                    "name": account["account_name"],
                    "tier": account["tier"],
                    "relationship": account["relationship"],
                    "on_list": int(account["on_target_list"] or 0),
                    "industry": account["industry"],
                    "stage": assessment["stage"],
                    "label": stage_label(assessment["stage"]),
                    "trend": assessment["trend"],
                    "confidence": assessment["confidence"],
                    "attention": assessment["attention"],
                    "action_id": rec.get("action_id") or "",
                    "title": rec.get("title") or "",
                    "who": rec.get("who") or "",
                    "channel": rec.get("channel") or "",
                    "reason": rec.get("reason") or "",
                    "draft": drafts.get(account["account_id"]) or {},
                    "trace": traces.get(account["account_id"]) or {},
                    "land_expand_note": assessment["land_expand_note"] or "",
                    "score": assessment["priority_score"],
                    "stage_guide": stage_guide_number(assessment["stage"]),
                    "stage_guide_line": stage_guide_line(assessment["stage"]),
                    "band": assessment["priority_band"] or "",
                    "icp_fit": assessment["icp_fit"] or "",
                    "priority": loads(assessment["priority_json"]),
                }
            )
        program_rows = []
        for budget in conn.execute("SELECT * FROM budget_recommendations WHERE review_date = ? ORDER BY program_id", (review,)):
            program = programs[budget["program_id"]]
            comparisons = [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM outcome_comparisons WHERE review_date = ? AND program_id = ?",
                    (review, budget["program_id"]),
                )
            ]
            program_rows.append(
                {
                    "program_id": budget["program_id"],
                    "name": program["program_name"],
                    "spend": program["spend"],
                    "evidence": budget["evidence_level"],
                    "verdict": budget["verdict"],
                    "text": budget["text"],
                    "comparisons": [
                        {
                            "comparison": row["comparison"],
                            "touched_outcome": row["touched_outcome"],
                            "touched_total": row["touched_total"],
                            "other_outcome": row["other_outcome"],
                            "other_total": row["other_total"],
                            "gap_points": row["gap_points"],
                            "too_few": row["too_few"],
                            "detail": row["detail"],
                        }
                        for row in comparisons
                    ],
                }
            )
        credits = []
        for row in conn.execute("SELECT * FROM credit_allocations WHERE review_date = ?", (review,)):
            credits.append(
                {
                    "rule_id": row["rule_id"],
                    "program_id": row["program_id"],
                    "name": programs[row["program_id"]]["program_name"],
                    "credit": row["credit"],
                    "is_top": row["is_top"],
                }
            )
        notice = conn.execute(
            "SELECT text FROM executive_summary WHERE review_date = ? AND item_key = 'credit'",
            (review,),
        ).fetchone()
        by_review[review] = {
            "rows": rows,
            "summary": [
                {"item_key": row["item_key"], "kind": row["kind"], "text": row["text"]}
                for row in conn.execute("SELECT * FROM executive_summary WHERE review_date = ? ORDER BY summary_id", (review,))
            ],
            "programs": program_rows,
            "credits": credits,
            "credit_notice": notice["text"] if notice else "",
            "measures": [
                {
                    "scope": row["scope"],
                    "window_days": row["window_days"],
                    "key": row["measure_key"],
                    "label": row["label"],
                    "value": row["value_text"],
                    "kind": row["kind"],
                    "detail": row["detail"],
                }
                for row in conn.execute(
                    "SELECT * FROM marketing_measures WHERE review_date = ? ORDER BY measure_id",
                    (review,),
                )
            ],
            "failures": [
                {
                    "mode_id": row["mode_id"],
                    "title": row["title"],
                    "account_name": row["account_name"],
                    "occurred_at": row["occurred_at"],
                    "detail": row["detail"],
                }
                for row in conn.execute("SELECT * FROM failure_modes WHERE review_date = ? ORDER BY failure_id", (review,))
            ],
        }
    counts = [
        {"code": row["issue_code"], "n": row["n"]}
        for row in conn.execute("SELECT issue_code, COUNT(*) AS n FROM data_quality_issues GROUP BY issue_code ORDER BY n DESC")
    ]
    samples = [
        {"code": row["issue_code"], "detail": row["detail"], "source_file": row["source_file"]}
        for row in conn.execute("SELECT issue_code, detail, source_file FROM data_quality_issues ORDER BY issue_id LIMIT 40")
    ]
    return {
        "copy": {
            "not_forecast": COPY["not_forecast"],
            "notes_caveat": COPY["notes_caveat"],
            "association": COPY["association"],
            "goal": COPY["goal"],
            "how_built": COPY["how_built"],
            "credit_rules": COPY["credit_rules"],
            "stage_guide": COPY["stage_guide"],
            "priority_score": COPY["priority_score"],
            "icp_keep": COPY["icp_keep"],
            "measures_not_cause": COPY["measures_not_cause"],
            "measures_illustration": COPY["measures_illustration"],
            "measures_windows": COPY["measures_windows"],
            "measures_unweighted": COPY["measures_unweighted"],
        },
        "reviews": reviews,
        "stages": [{"id": row["id"], "display": row["display"]} for row in cfg["stages"]["stages"]],
        "accounts": [
            {
                "account_id": row["account_id"],
                "name": row["account_name"],
                "tier": row["tier"],
                "relationship": row["relationship"],
                "on_list": int(row["on_target_list"] or 0),
                "industry": row["industry"],
                "annual_revenue": row["annual_revenue"],
                "employee_count": row["employee_count"],
                "geography": row["geography"],
                "tech_budget": row["tech_budget"],
                "company_size": row["company_size"],
            }
            for row in accounts
        ],
        "by_review": by_review,
        "details": details,
        "quality": {"counts": counts, "samples": samples, "ai_line": quality_line(conn) + " " + draft_quality_line(conn)},
        "trace_records": {str(key): value for key, value in describe_records(conn, cited_ids, cfg).items()},
        "trace_rules": rule_texts(cfg),
        # finished sentences only: no {template} reaches the page
        "trace_words": {key: value for key, value in ((cfg.get("trace") or {}).get("words") or {}).items() if "{" not in str(value)},
        "ai": {"label": status_line(cfg) + " · " + draft_status_line(cfg)},
    }


def dumps(conn: sqlite3.Connection) -> str:
    return json.dumps(build(conn), ensure_ascii=False, separators=(",", ":"))


def _group(conn, sql: str, key: str) -> dict:
    grouped: dict[str, list] = {}
    for row in conn.execute(sql):
        grouped.setdefault(row[key], []).append(dict(row))
    return grouped


def _by_review(rows: list[dict], shape) -> dict:
    out: dict[str, list] = {}
    for row in rows:
        out.setdefault(row["review_date"], []).append(shape(row))
    return out


def _contact(row: dict, first_known: str = "") -> dict:
    return {
        "name": row["person_name"],
        # the first day a record naming this person had happened and arrived; "" when no record is dated
        "first_known": first_known,
        "role": row["role"],
        "decision_maker": row["decision_maker"],
        "influential": row["influential"],
        "stale": row["stale"],
        "left_date": row["left_date"],
        "seen_by_marketing": row["seen_by_marketing"],
    }


def _opp(row: dict, revisions: list[dict] | None = None) -> dict:
    return {
        "opportunity_id": row["opportunity_id"],
        "name": row["opportunity_name"],
        "fee": row["fee"],
        "contract_type": row["contract_type"],
        "opened_at": row["opened_at"],
        "revisions": revisions or [],
    }


def _signal(row: dict) -> dict:
    return {
        "occurred_at": row["occurred_at"],
        "received_at": row["received_at"],
        "signal_type": row["signal_type"],
        "summary": row["summary"],
        "match_confidence": row["match_confidence"],
        "program_id": row["program_id"],
        "person_name": row["person_name"],
        "role": row["role"],
        "source_file": row["source_file"],
        "counts_for_stage": row["counts_for_stage"],
        "read_by": (loads(row.get("attributes_json") or "{}") or {}).get("read_by") or "",
    }
