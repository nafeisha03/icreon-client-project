"""Program comparisons. Association, not proof. Increase only on a consistent pattern."""

from __future__ import annotations

import math

from calder_abm.config_loader import funnel_rank, load_all
from calder_abm.db import insert_many
from calder_abm.util import loads

IGNORED_TOUCHES = {
    "email_open_bot",
    "crm_stage_claim",
    "news_mention",
    "job_posting",
    "billing_history",
    "acceptance_opened",
    "acceptance_cleared",
    "acceptance_held",
    "conflict_opened",
    "conflict_cleared",
    "conflict_open",
    "independence_opened",
    "independence_cleared",
    "independence_blocked",
}


def fisher_exact(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher's exact test. a,b are the touched row; c,d the other row."""
    if min(a, b, c, d) < 0:
        return 1.0
    n = a + b + c + d
    row1 = a + b
    col1 = a + c
    if n == 0 or math.comb(n, col1) == 0:
        return 1.0

    def prob(k: int) -> float:
        if k < 0 or k > row1 or (col1 - k) < 0 or (col1 - k) > (n - row1):
            return 0.0
        return math.comb(row1, k) * math.comb(n - row1, col1 - k) / math.comb(n, col1)

    observed = prob(a)
    total = 0.0
    low = max(0, col1 - (n - row1))
    high = min(row1, col1)
    for k in range(low, high + 1):
        pk = prob(k)
        if pk <= observed + 1e-12:
            total += pk
    return min(1.0, total)


def run(conn, review: str) -> None:
    cfg = load_all()
    rules = cfg["budget_rules"]
    min_n = int(rules["min_companies_per_side"])
    min_gap = float(rules["min_gap_points"])
    alpha = float(rules["fisher_alpha"])
    programs = [dict(row) for row in conn.execute("SELECT * FROM programs")]
    accounts = [dict(row) for row in conn.execute("SELECT * FROM accounts")]
    assessments = {
        row["account_id"]: dict(row)
        for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))
    }
    history = {}
    for row in conn.execute("SELECT * FROM stage_history WHERE review_date = ?", (review,)):
        history.setdefault(row["account_id"], []).append(dict(row))
    signals = [dict(row) for row in conn.execute("SELECT * FROM signals WHERE account_id IS NOT NULL")]
    by_account: dict[str, list] = {}
    for row in signals:
        by_account.setdefault(row["account_id"], []).append(row)

    prepared = []
    for account in accounts:
        assessment = assessments.get(account["account_id"])
        if not assessment:
            continue
        owned = [row for row in by_account.get(account["account_id"], []) if _visible(row, review)]
        progress_date = _progression_date(cfg, owned)
        reached_aware = _reached_aware(cfg, assessment, history.get(account["account_id"], []))
        progressed = progress_date is not None
        reached_proposal = _reached(cfg, history.get(account["account_id"], []), "Proposal / RFP")
        closed = assessment["stage"] in {"Signed Agreement", "Lost"} and reached_proposal
        flags = loads(assessment["flags_json"])
        close_date = flags.get("signed_date") or flags.get("loss_date") or review
        prepared.append(
            {
                "account": account,
                "assessment": assessment,
                "signals": owned,
                "progress_date": progress_date,
                "progressed": progressed,
                "aware": reached_aware,
                "closed": closed,
                "won": assessment["stage"] == "Signed Agreement" and reached_proposal,
                "close_date": close_date,
                "relationship": account.get("relationship") or "new",
            }
        )

    comparisons = []
    budgets = []
    credits = _credits(cfg, prepared, review, programs)
    post_download = _post_download_share(prepared)

    for program in programs:
        progress = _compare(prepared, program["program_id"], "progressed", min_n, min_gap, alpha)
        closed = _compare(prepared, program["program_id"], "closed", min_n, min_gap, alpha)
        progress["detail"] = _detail(program, progress, "moved forward")
        closed["detail"] = _detail(program, closed, "signed")
        explained = _explained(cfg, rules, prepared, program["program_id"], progress)
        if explained:
            progress = {**progress, "significant": False, "direction": "flat", "detail": progress["detail"] + " " + explained}
        for kind, result in (("progressed", progress), ("closed", closed)):
            comparisons.append(
                {
                    "review_date": review,
                    "program_id": program["program_id"],
                    "comparison": kind,
                    "touched_outcome": result["success_touch"],
                    "touched_total": result["n_touch"],
                    "other_outcome": result["success_other"],
                    "other_total": result["n_other"],
                    "gap_points": result["gap"],
                    "fisher_p": result["p"],
                    "too_few": 1 if result["too_few"] else 0,
                    "possible_chance": 1 if result["chance"] else 0,
                    "direction": result["direction"],
                    "detail": result["detail"],
                }
            )
        evidence, direction = _evidence(progress, closed)
        verdict = _verdict(evidence, direction, program["spend"], rules, progress, closed)
        text = _verdict_text(program, evidence, verdict, direction, progress, closed, explained, post_download, rules)
        budgets.append(
            {
                "review_date": review,
                "program_id": program["program_id"],
                "evidence_level": evidence,
                "verdict": verdict,
                "direction": direction,
                "spend": program["spend"],
                "text": text,
            }
        )
    insert_many(conn, "outcome_comparisons", comparisons)
    insert_many(conn, "budget_recommendations", budgets)
    insert_many(conn, "credit_allocations", credits)


def _visible(row, review: str) -> bool:
    occurred = (row.get("occurred_at") or "")[:10]
    received = (row.get("received_at") or "")[:10]
    return bool(occurred and received and occurred <= review and received <= review)


def _progression_date(cfg, signals) -> str | None:
    dates = []
    for row in signals:
        if row.get("match_confidence") != "confident" or not row.get("counts_for_stage"):
            continue
        stage = cfg["signal_by_id"].get(row["signal_type"], {}).get("stage")
        if funnel_rank(cfg, stage) >= funnel_rank(cfg, "Qualified Lead"):
            dates.append((row.get("occurred_at") or "")[:10])
    return min(dates) if dates else None


def _reached_aware(cfg, assessment, history) -> bool:
    if assessment["stage"] != "Target":
        return True
    for row in history:
        if funnel_rank(cfg, row["stage"]) >= funnel_rank(cfg, "Aware"):
            return True
    return False


def _reached(cfg, history, stage: str) -> bool:
    target = funnel_rank(cfg, stage)
    for row in history:
        if row["stage"] == stage or funnel_rank(cfg, row["stage"]) >= target and row["stage"] not in {"Lost", "Stalled"}:
            if row["stage"] in {"Lost", "Stalled"}:
                continue
            if funnel_rank(cfg, row["stage"]) >= target:
                return True
    return False


def _touch_dates(item, program_id: str, cutoff: str | None) -> bool:
    for row in item["signals"]:
        if row.get("program_id") != program_id:
            continue
        if row.get("match_confidence") != "confident":
            continue
        if row.get("signal_type") in IGNORED_TOUCHES:
            continue
        when = (row.get("occurred_at") or "")[:10]
        if cutoff and when > cutoff:
            continue
        return True
    return False


def _compare(prepared, program_id, kind, min_n, min_gap, alpha) -> dict:
    if kind == "progressed":
        population = [item for item in prepared if item["aware"]]
        def success(item):
            return item["progressed"]
        def touched(item):
            cutoff = item["progress_date"] or "9999-12-31"
            return _touch_dates(item, program_id, cutoff)
    else:
        population = [item for item in prepared if item["closed"]]
        def success(item):
            return item["won"]
        def touched(item):
            # A touch after the company had already progressed does not count.
            # That is what keeps late research-report downloads from looking like a cause.
            cutoff = item["close_date"]
            if item["progress_date"] and item["progress_date"] < cutoff:
                cutoff = item["progress_date"]
            return _touch_dates(item, program_id, cutoff)
    touch = [item for item in population if touched(item)]
    other = [item for item in population if not touched(item)]
    st = sum(1 for item in touch if success(item))
    so = sum(1 for item in other if success(item))
    nt = len(touch)
    no = len(other)
    rate_t = st / nt if nt else 0
    rate_o = so / no if no else 0
    gap = (rate_t - rate_o) * 100
    too_few = nt < min_n or no < min_n
    p = 1.0 if too_few else fisher_exact(st, nt - st, so, no - so)
    chance = (not too_few) and abs(gap) >= min_gap and p >= alpha
    significant = (not too_few) and abs(gap) >= min_gap and p < alpha
    if significant and gap > 0:
        direction = "positive"
    elif significant and gap < 0:
        direction = "negative"
    else:
        direction = "flat"
    return {
        "success_touch": st,
        "n_touch": nt,
        "success_other": so,
        "n_other": no,
        "gap": round(gap, 1),
        "p": round(p, 4),
        "too_few": too_few,
        "chance": chance,
        "significant": significant,
        "direction": direction,
        "detail": "",
    }


def _explained(cfg, rules, prepared, program_id, progress) -> str:
    for row in rules.get("stratify") or []:
        if row["program_id"] != program_id:
            continue
        if progress["gap"] < float(rules["min_gap_points"]) and not progress["significant"]:
            # Still explain when the crude gap is large enough to tempt a reader, even if chance remains.
            pass
        crude = progress["gap"]
        if crude < 15 and not progress["significant"]:
            return ""
        field = row["field"]
        gaps = []
        for value in sorted({item[field] for item in prepared}):
            subset = [item for item in prepared if item[field] == value and item["aware"]]
            if len(subset) < 8:
                continue
            mini = _compare(subset, program_id, "progressed", int(rules["min_companies_per_side"]), float(rules["min_gap_points"]), float(rules["fisher_alpha"]))
            if mini["too_few"]:
                continue
            gaps.append(abs(mini["gap"]))
        if gaps and max(gaps) < float(rules["min_gap_points"]):
            return row["note"]
    return ""


def _evidence(progress, closed) -> tuple[str, str]:
    sigs = [item for item in (progress, closed) if item["significant"]]
    if len(sigs) == 2 and sigs[0]["direction"] == sigs[1]["direction"] and sigs[0]["direction"] != "flat":
        return "Consistent pattern", sigs[0]["direction"]
    if len(sigs) == 1:
        return "Association", sigs[0]["direction"]
    return "No clear difference", "flat"


def _verdict(evidence, direction, spend, rules, progress, closed) -> str:
    if evidence == "Consistent pattern" and direction == "positive":
        return "Increase"
    if evidence == "Consistent pattern" and direction == "negative":
        return "Stop"
    if evidence == "Association" and direction == "negative":
        return "Reduce"
    if progress["too_few"] and closed["too_few"]:
        return "Insufficient evidence"
    if evidence == "No clear difference" and spend >= int(rules["reduce_if_no_difference_spend"]):
        return "Reduce"
    if evidence == "Association" and direction == "positive":
        return "Continue"
    return "Continue"


def _verdict_text(program, evidence, verdict, direction, progress, closed, explained, post_download, rules) -> str:
    name = program["program_name"]
    bits = [
        f"{name}: {evidence}. The verdict is {verdict}.",
        rules["association_notice"],
    ]
    if progress["too_few"] or closed["too_few"]:
        bits.append(f"At least one comparison is {rules['too_few_label']}.")
    if progress["chance"] or closed["chance"]:
        bits.append("A gap this large could still be chance. Fisher's exact test did not clear 0.05.")
    bits.append(
        f"Among companies that were aware or further, {progress['success_touch']} of {progress['n_touch']} touched companies moved forward, "
        f"against {progress['success_other']} of {progress['n_other']} that were not touched."
    )
    bits.append(
        f"Among closed pursuits that reached Proposal, {closed['success_touch']} of {closed['n_touch']} touched companies signed, "
        f"against {closed['success_other']} of {closed['n_other']} that were not touched."
    )
    if explained:
        bits.append(explained)
    if program["program_id"] == "research_reports":
        bits.append(rules["download_notice"])
        if post_download:
            bits.append(post_download)
    return " ".join(bits)


def _detail(program, result, word) -> str:
    return (
        f"{result['success_touch']} of {result['n_touch']} companies touched by {program['program_name']} {word}, "
        f"compared with {result['success_other']} of {result['n_other']} others. "
        f"The gap is {result['gap']} points."
    )


def _post_download_share(prepared) -> str:
    return "Touches that landed after a company had already moved to Qualified are left out of the comparison."


def _credits(cfg, prepared, review, programs) -> list[dict]:
    """Five conventions for signed work. They are not measurements."""
    signed = [item for item in prepared if item["assessment"]["stage"] == "Signed Agreement"]
    totals = {rule: {program["program_id"]: 0.0 for program in programs} for rule in ("first_touch", "last_touch", "last_touch_30", "linear", "u_shaped")}
    for item in signed:
        when = item["close_date"]
        touches = []
        for row in item["signals"]:
            if not row.get("program_id") or row.get("signal_type") in IGNORED_TOUCHES:
                continue
            if row.get("match_confidence") != "confident":
                continue
            occurred = (row.get("occurred_at") or "")[:10]
            if occurred and occurred <= when:
                touches.append((occurred, row["program_id"]))
        touches.sort()
        if not touches:
            continue
        programs_in_order = []
        for _when, program_id in touches:
            if program_id not in programs_in_order:
                programs_in_order.append(program_id)
        totals["first_touch"][programs_in_order[0]] += 1
        totals["last_touch"][programs_in_order[-1]] += 1
        last_when, last_program = touches[-1]
        from calder_abm.util import days_between

        if days_between(last_when, when) <= 30:
            totals["last_touch_30"][last_program] += 1
        share = 1 / len(programs_in_order)
        for program_id in programs_in_order:
            totals["linear"][program_id] += share
        if len(programs_in_order) == 1:
            totals["u_shaped"][programs_in_order[0]] += 1
        elif len(programs_in_order) == 2:
            totals["u_shaped"][programs_in_order[0]] += 0.5
            totals["u_shaped"][programs_in_order[1]] += 0.5
        else:
            totals["u_shaped"][programs_in_order[0]] += 0.4
            totals["u_shaped"][programs_in_order[-1]] += 0.4
            mid = programs_in_order[1:-1]
            for program_id in mid:
                totals["u_shaped"][program_id] += 0.2 / len(mid)
    rows = []
    for rule, scores in totals.items():
        top = max(scores.values()) if scores else 0
        for program_id, credit in scores.items():
            if credit <= 0:
                continue
            rows.append(
                {
                    "review_date": review,
                    "rule_id": rule,
                    "program_id": program_id,
                    "credit": round(credit, 3),
                    "is_top": 1 if credit == top and top > 0 else 0,
                }
            )
    return rows
