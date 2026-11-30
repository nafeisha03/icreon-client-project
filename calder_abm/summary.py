"""The short brief a partner can read at the top of the pack."""

from __future__ import annotations

from collections import Counter

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.opportunity_view import fee_as_of, load_revisions
from calder_abm.text import COPY, inferred_sentence, known_sentence, review_label, stage_label
from calder_abm.util import money


def run(conn, review: str) -> None:
    cfg = load_all()
    goal = cfg["scenario"]["goal"]
    assessments = [dict(row) for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))]
    accounts = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM accounts")}
    opps = [dict(row) for row in conn.execute("SELECT * FROM opportunities")]
    history = {}
    for row in conn.execute("SELECT account_id, stage FROM stage_history WHERE review_date = ?", (review,)):
        history.setdefault(row["account_id"], set()).add(row["stage"])
    budgets = [dict(row) for row in conn.execute("SELECT * FROM budget_recommendations WHERE review_date = ?", (review,))]
    programs = {row["program_id"]: row["program_name"] for row in conn.execute("SELECT * FROM programs")}
    credits = [dict(row) for row in conn.execute("SELECT * FROM credit_allocations WHERE review_date = ?", (review,))]
    issues = conn.execute("SELECT COUNT(*) AS n FROM data_quality_issues").fetchone()["n"]
    signed_ids = [row["account_id"] for row in assessments if row["stage"] == "Signed Agreement"]
    goal_min = int(goal["goal_sized_min_fee"])
    revisions = load_revisions(conn)
    signed_fees = []
    for opp in opps:
        if opp["account_id"] not in signed_ids:
            continue
        # A fee counts only when its own row had happened and arrived.
        fee = fee_as_of(revisions.get(opp["opportunity_id"], []), review)
        if fee is None:
            continue
        signed_fees.append(fee)
    goal_date = goal["by_date"]
    happened_by = review if review < goal_date else goal_date
    by_goal = _signed_by(conn, revisions, happened_by, review, goal_min)
    by_review = _signed_by(conn, revisions, review, review, goal_min)
    goal_when = review_label(goal_date).split(" (")[0]
    if review < goal_date:
        goal_line = (
            f"{by_goal} goal-sized engagements have been signed so far. "
            f"The goal is {goal['signed_engagements']} by {goal_when}."
        )
    else:
        goal_line = (
            f"By {goal_when}, {by_goal} goal-sized engagements had been signed. "
            f"The goal was {goal['signed_engagements']}."
        )
    stage_counts = Counter(row["stage"] for row in assessments)
    attention_counts = Counter(row["attention"] or "Nurture" for row in assessments)
    on_list = sum(1 for row in assessments if accounts[row["account_id"]]["on_target_list"])
    off_list = len(assessments) - on_list
    lines = []
    lines.append(("goal", "KNOWN", None, COPY["goal"]))
    lines.append(
        (
            "signed_now",
            "KNOWN",
            None,
            known_sentence(
                f"As of {{date}}, {len(signed_ids)} companies are signed. "
                f"{by_review} of the signed engagements are at or above {money(goal_min)}. "
                f"{goal_line}",
                review,
            ).replace("Known. As of", "Known. As of"),
        )
    )
    # The helper adds "Known. " already via known_sentence. Good.
    value = sum(signed_fees)
    lines.append(
        (
            "signed_value",
            "KNOWN",
            None,
            f"Known. Signed fees on the record add up to {money(value)}. The smaller discovery fees are included in that total and called out on the company page.",
        )
    )
    lines.append(("counts_note", "INFERRED", "STG-COUNTS", inferred_sentence("STG-COUNTS", COPY["not_forecast"])))
    order = [row["id"] for row in cfg["stages"]["stages"]]
    count_bits = [f"{stage_label(stage)} {stage_counts.get(stage, 0)}" for stage in order if stage_counts.get(stage, 0)]
    lines.append(
        (
            "stage_counts",
            "KNOWN",
            None,
            "Known. " + "; ".join(count_bits) + f". {on_list} were on the original target list and {off_list} were not.",
        )
    )
    att_bits = [f"{name} {attention_counts.get(name, 0)}" for name in ["Won", "Find out", "Act now", "Push", "Reduce spend", "Nurture"]]
    lines.append(("attention", "INFERRED", "ATT-COUNTS", inferred_sentence("ATT-COUNTS", "Attention: " + ", ".join(att_bits) + ".")))
    immediate = sum(1 for row in assessments if row.get("priority_band") == "Immediate attention")
    outside = sum(1 for row in assessments if row.get("icp_fit") == "Outside the profile" and row["stage"] != "Lost")
    lines.append(
        (
            "priority",
            "INFERRED",
            "PRI-SUMMARY",
            inferred_sentence(
                "PRI-SUMMARY",
                f"{immediate} companies are in the immediate-attention band. "
                f"{outside} companies sit outside the ideal customer profile and stay on the list. "
                "A profile miss does not close a pursuit. The score is a sum of written rules, not a probability.",
            ),
        )
    )
    for budget in budgets:
        if budget["verdict"] in {"Increase", "Reduce", "Stop", "Insufficient evidence"}:
            lines.append(
                (
                    f"budget-{budget['program_id']}",
                    "INFERRED",
                    "BUDGET",
                    inferred_sentence("BUDGET", budget["text"]),
                )
            )
    notice = _credit_notice(credits, programs, cfg)
    lines.append(("credit", "INFERRED", "CREDIT", inferred_sentence("CREDIT", notice)))
    lines.append(
        (
            "quality",
            "KNOWN",
            None,
            f"Known. The cleaner logged {issues} data-quality notes. Nothing in those notes was repaired in silence.",
        )
    )
    lines.append(("notes", "INFERRED", "NOTES", inferred_sentence("NOTES", COPY["notes_caveat"])))
    after = _after_stage_sentence(cfg, assessments, history)
    lines.append(("after_stage", "KNOWN", None, "Known. " + after))
    rows = [
        {"review_date": review, "item_key": key, "kind": kind, "rule_id": rule_id, "text": text}
        for key, kind, rule_id, text in lines
    ]
    insert_many(conn, "executive_summary", rows)


def _signed_by(conn, revisions: dict, happened_by: str, arrived_by: str, goal_min: int) -> int:
    """Goal-sized signings that had happened by happened_by and arrived by arrived_by."""
    rows = conn.execute(
        """
        SELECT s.signal_id, s.opportunity_id
        FROM signals s
        WHERE s.signal_type = 'agreement_signed'
          AND s.occurred_at <= ?
          AND s.received_at <= ?
          AND s.match_confidence = 'confident'
        """,
        (happened_by, arrived_by),
    ).fetchall()
    seen = set()
    count = 0
    for row in rows:
        key = row["opportunity_id"] or f"signal:{row['signal_id']}"
        if key in seen:
            continue
        seen.add(key)
        fee = fee_as_of(revisions.get(row["opportunity_id"], []), arrived_by) if row["opportunity_id"] else None
        if fee is not None and fee >= goal_min:
            count += 1
    return count


def _credit_notice(credits, programs, cfg) -> str:
    tops = {}
    for row in credits:
        if row["is_top"]:
            tops.setdefault(row["rule_id"], set()).add(programs.get(row["program_id"], row["program_id"]))
    winners = []
    for names in tops.values():
        winners.append(" / ".join(sorted(names)))
    unique = set(winners)
    base = cfg["budget_rules"]["credit_notice"]
    if len(unique) > 1:
        return base
    if unique:
        return "The credit rules agree on " + next(iter(unique)) + ". They are still conventions, not measurements."
    return "There is not enough signed work yet to compare the credit rules. They are conventions, not measurements."


def _after_stage_sentence(cfg, assessments, history) -> str:
    """Counts of what happened after each stage. Not a forecast."""
    now = {row["account_id"]: row["stage"] for row in assessments}
    bits = []
    for stage_row in cfg["stages"]["stages"]:
        stage = stage_row["id"]
        if stage_row["funnel_rank"] < 3:
            continue
        if stage in {"Stalled", "Lost"}:
            continue
        reached = [account_id for account_id, stages in history.items() if stage in stages or _higher(cfg, stages, stage)]
        if not reached:
            continue
        further = 0
        stalled = 0
        lost = 0
        still = 0
        signed = 0
        for account_id in reached:
            current = now.get(account_id)
            if current == "Signed Agreement":
                signed += 1
            elif current == "Lost":
                lost += 1
            elif current == "Stalled":
                stalled += 1
            elif current == stage:
                still += 1
            elif _rank(cfg, current) > _rank(cfg, stage):
                further += 1
            else:
                still += 1
        bits.append(
            f"Of {len(reached)} companies that reached {stage_row['display']}, {further} moved further, {signed} are signed, {stalled} are stalled, {lost} are closed lost, and {still} are still there."
        )
    return " ".join(bits) if bits else "No company has reached Qualified yet."


def _rank(cfg, stage: str) -> int:
    row = cfg["stage_by_id"].get(stage)
    if not row:
        return -1
    return int(row["funnel_rank"])


def _higher(cfg, stages: set, stage: str) -> bool:
    rank = _rank(cfg, stage)
    return any(_rank(cfg, item) > rank and item not in {"Lost", "Stalled"} for item in stages)
