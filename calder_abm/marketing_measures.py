"""Marketing measures. Counts and ratios from the records, never a cause or a forecast."""

from __future__ import annotations

from calder_abm.config_loader import funnel_rank, load_all
from calder_abm.db import insert_many
from calder_abm.util import add_days, days_between, loads, long_date, money


def run(conn, review: str) -> None:
    cfg = load_all()
    rules = cfg["marketing_measures"]
    programs = [dict(row) for row in conn.execute("SELECT * FROM programs ORDER BY program_name")]
    accounts = [dict(row) for row in conn.execute("SELECT account_id FROM accounts")]
    history = _history(conn, review)
    assessments = {
        row["account_id"]: dict(row)
        for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))
    }
    opportunities = _opportunities(conn, review)
    signatures = _signatures(conn, review, cfg, rules)
    signals = [dict(row) for row in conn.execute("SELECT account_id, program_id, occurred_at, received_at FROM signals WHERE account_id IS NOT NULL")]
    facts = [
        _facts(
            account["account_id"],
            history.get(account["account_id"], []),
            assessments.get(account["account_id"]),
            opportunities,
            review,
            cfg,
            rules,
            signatures.get(account["account_id"], []),
        )
        for account in accounts
    ]
    by_id = {row["account_id"]: row for row in facts}
    goal_min = int(cfg["scenario"]["goal"]["goal_sized_min_fee"])
    left_out = _probable_left_out(conn, review)
    rows: list[dict] = []
    rows.extend(_firm_snapshot(facts, programs, review, rules, goal_min, left_out))
    for window in rules["windows"]:
        rows.extend(_firm_window(facts, review, window, rules))
    for program in programs:
        rows.extend(_program(program, by_id, signals, review, rules))
    insert_many(conn, "marketing_measures", rows)


def _history(conn, review: str) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in conn.execute(
        "SELECT account_id, occurred_at, stage FROM stage_history WHERE review_date = ?",
        (review,),
    ):
        grouped.setdefault(row["account_id"], []).append(dict(row))
    return grouped


def _opportunities(conn, review: str) -> list[dict]:
    """Reconstruct fees and opportunity existence from records known at the cutoff.

    The opportunities table contains the final master, including future updates.
    It cannot supply historical monetary facts or receipt dates.
    """
    grouped: dict[tuple[str, str], dict] = {}
    for raw in conn.execute(
        """
        SELECT r.*, m.account_id FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'opportunity' AND m.account_id IS NOT NULL
          AND m.confidence = 'confident'
        ORDER BY r.occurred_at, r.received_at, r.record_id
        """
    ):
        row = dict(raw)
        if not _visible(row, review) or not row.get("opportunity_id"):
            continue
        key = (row["account_id"], row["opportunity_id"])
        slot = grouped.setdefault(key, {
            "account_id": row["account_id"], "opportunity_id": row["opportunity_id"],
            "opened_at": row["occurred_at"][:10], "fee": None,
        })
        value = loads(row.get("attributes_json")).get("fee")
        if value is not None and str(value).strip():
            try:
                fee = int(float(value))
            except (ValueError, TypeError, OverflowError):
                continue
            if fee >= 0:
                slot["fee"] = fee
    return list(grouped.values())


def _probable_left_out(conn, review: str) -> int:
    """Opportunities known by the review date whose only company match is probable."""
    confident = set()
    probable = set()
    for raw in conn.execute(
        """
        SELECT r.opportunity_id, r.occurred_at, r.received_at, m.account_id, m.confidence
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'opportunity' AND m.account_id IS NOT NULL
          AND r.opportunity_id IS NOT NULL AND r.opportunity_id != ''
        """
    ):
        row = dict(raw)
        if not _visible(row, review):
            continue
        key = (row["account_id"], row["opportunity_id"])
        if row["confidence"] == "confident":
            confident.add(key)
        elif row["confidence"] == "probable":
            probable.add(key)
    return len(probable - confident)


def _signatures(conn, review: str, cfg: dict, rules: dict) -> dict[str, list[dict]]:
    signed_types = {
        key for key, meta in cfg["signal_by_id"].items()
        if meta.get("stage") == rules["signed_stage"] and meta.get("counts_for_stage")
    }
    grouped: dict[str, list[dict]] = {}
    for raw in conn.execute(
        "SELECT account_id, opportunity_id, signal_type, occurred_at, received_at "
        "FROM signals WHERE account_id IS NOT NULL AND counts_for_stage = 1 "
        "AND match_confidence = 'confident'"
    ):
        row = dict(raw)
        if row["signal_type"] in signed_types and _visible(row, review):
            grouped.setdefault(row["account_id"], []).append(row)
    return grouped


def _facts(account_id: str, history: list[dict], assessment: dict | None, opportunities: list[dict], review: str, cfg: dict, rules: dict, signatures: list[dict]) -> dict:
    stage = (assessment or {}).get("stage") or ""
    flags = loads((assessment or {}).get("flags_json"))
    primary_id = (assessment or {}).get("primary_opportunity_id")
    own = [row for row in opportunities if row["account_id"] == account_id]
    primary = next((row for row in own if row["opportunity_id"] == primary_id), None)
    signed_ids = {row.get("opportunity_id") for row in signatures}
    # An untagged signature can identify a contract only for a single pursuit.
    if None in signed_ids or "" in signed_ids:
        signed_ids.discard(None)
        signed_ids.discard("")
        if len(own) == 1:
            signed_ids.add(own[0]["opportunity_id"])
        else:
            signed_ids.add(None)
    fees_by_id = {row["opportunity_id"]: row["fee"] for row in own}
    signed_fees = [fees_by_id[key] for key in signed_ids if fees_by_id.get(key) is not None]
    missing_signed_fees = sum(fees_by_id.get(key) is None for key in signed_ids)
    return {
        "account_id": account_id,
        "stage": stage,
        "open": stage in set(rules["open_stages"]),
        "signed": stage == rules["signed_stage"],
        "lead_on": _first_on(history, rules["lead_min_stage"], cfg),
        "mql_on": _first_on(history, rules["mql_min_stage"], cfg),
        "sql_on": _first_on(history, rules["sql_min_stage"], cfg),
        "proposal_on": _first_on(history, rules["proposal_min_stage"], cfg),
        "signed_on": _signed_on(history, flags, rules, cfg),
        "first_signed_on": min((row["occurred_at"][:10] for row in signatures), default=""),
        "has_opportunity": bool(own),
        "primary_fee": primary["fee"] if primary else None,
        "signed_fees": signed_fees,
        "missing_signed_fees": missing_signed_fees,
        "cycle_start": _cycle_start(history),
    }


def _first_on(history: list[dict], min_stage: str, cfg: dict) -> str:
    floor = funnel_rank(cfg, min_stage)
    dates = []
    for row in history:
        stage = row["stage"]
        when = (row.get("occurred_at") or "")[:10]
        if not when:
            continue
        if stage == "Signed Agreement" or funnel_rank(cfg, stage) >= floor:
            dates.append(when)
    return min(dates) if dates else ""


def _signed_on(history: list[dict], flags: dict, rules: dict, cfg: dict) -> str:
    when = (flags.get("signed_date") or "")[:10]
    if when:
        return when
    dates = [
        (row.get("occurred_at") or "")[:10]
        for row in history
        if row["stage"] == rules["signed_stage"] and (row.get("occurred_at") or "")[:10]
    ]
    return min(dates) if dates else ""


def _cycle_start(history: list[dict]) -> str:
    dates = [
        (row.get("occurred_at") or "")[:10]
        for row in history
        if row["stage"] not in ("Target",) and (row.get("occurred_at") or "")[:10]
    ]
    return min(dates) if dates else ""


def _in_window(when: str, review: str, window: int) -> bool:
    if not when:
        return False
    return add_days(review, -window) < when <= review


def _firm_snapshot(facts: list[dict], programs: list[dict], review: str, rules: dict, goal_min: int, left_out: int) -> list[dict]:
    when = long_date(review)
    leads = [row for row in facts if row["lead_on"]]
    mqls = [row for row in facts if row["mql_on"]]
    sqls = [row for row in facts if row["sql_on"]]
    with_opp = [row for row in leads if row["has_opportunity"]]
    signed = [row for row in facts if row["signed"]]
    won_from_opportunity = [row for row in with_opp if row["signed"]]
    budget = sum(int(row["spend"]) for row in programs)
    open_rows = [row for row in facts if row["open"]]
    priced = [row["primary_fee"] for row in open_rows if row["primary_fee"] is not None]
    missing_fee = len(open_rows) - len(priced)
    deal_fees = [fee for row in signed for fee in row["signed_fees"]]
    cycles = []
    missing_cycle = 0
    for row in signed:
        end = row["signed_on"]
        start = row["cycle_start"]
        if start and end and end >= start:
            cycles.append(days_between(start, end))
        else:
            missing_cycle += 1
    minimum = int(rules["min_for_ratio"])
    thin = rules["too_few_label"]
    rows = [
        _row(review, "firm", None, "campaign_cost", "Campaign cost", budget, "Known",
             f"The recorded marketing budget is {money(budget)}.",
             "This is the full budget on file. The files do not say how much had been spent by this date."),
        _count(review, None, "leads", "Leads", len(leads),
               f"{len(leads)} companies had reached Identified — aware or further by {when}.",
               "Identified — target alone is not a lead. Signed counts as further along."),
        _count(review, None, "mqls", "Marketing-qualified", len(mqls),
               f"{len(mqls)} companies had reached Qualified by {when}.",
               "Marketing-qualified means the record reached Qualified. The stage name is unchanged."),
        _count(review, None, "sqls", "Sales-qualified", len(sqls),
               f"{len(sqls)} companies had reached Discovery by {when}.",
               "Sales-qualified means the record reached Discovery. The stage name is unchanged."),
        _count(review, None, "opportunities", "Opportunities", len(with_opp),
               f"{len(with_opp)} leads have an opportunity dated on or before {when}.",
               "An opportunity counts only from a confidently matched record that had both happened and arrived by the review date."),
        _left_out(review, left_out),
        _count(review, None, "deals", "Signed agreements", len(signed),
               f"{len(signed)} companies were at Signed on {when}.",
               "This is the stage on this date. It does not mean each company signed on this date. It is a count, not a forecast."),
        _ratio(review, None, "lead_to_opportunity", "Lead to opportunity", len(with_opp), len(leads), minimum, thin,
               f"{len(with_opp)} of {len(leads)} leads have an opportunity on the file.",
               "This is a count of leads with an opportunity. It is not a forecast of the rest."),
        _ratio(review, None, "opportunity_to_deal", "Opportunity to deal", len(won_from_opportunity), len(with_opp), minimum, thin,
               f"{len(won_from_opportunity)} of {len(with_opp)} leads with an opportunity were at Signed on this date.",
               "This uses the same companies as the Opportunities count. Open and closed-lost opportunities stay in the second number. Each company counts once. The words mean the stage on this date, not that they signed on this date."),
        _pipeline(review, priced, missing_fee, open_rows),
        _average(review, deal_fees, minimum, thin),
        _primary_average(review, deal_fees, goal_min, minimum, thin),
        _cycle(review, cycles, missing_cycle, minimum, thin),
        _per(review, None, "cost_per_lead", "Cost per lead", budget, len(leads), minimum, thin,
             "The two-year marketing budget divided by leads.",
             "This is the full two-year budget on file, not spend by this date. This does not show that marketing created the leads."),
        _per(review, None, "acquisition_cost", "Cost per signed company", budget, len(signed), minimum, thin,
             "The two-year marketing budget divided by signed companies.",
             "This is the full two-year budget on file, not spend by this date. Delivery cost and staff time are not on the file. This does not show what it cost to win each company."),
        _return(review, deal_fees, signed, budget, minimum, thin),
    ]
    return rows


def _firm_window(facts: list[dict], review: str, window: int, rules: dict) -> list[dict]:
    when = long_date(review)
    specs = (
        ("leads", "Leads", "lead_on", "Identified — aware or further"),
        ("mqls", "Marketing-qualified", "mql_on", "Qualified"),
        ("sqls", "Sales-qualified", "sql_on", "Discovery"),
        ("deals", "Signed agreements", "first_signed_on", "Signed"),
    )
    rows = []
    for key, label, field, words in specs:
        chosen = [row for row in facts if _in_window(row[field], review, window)]
        rows.append(
            _count(
                review,
                window,
                key,
                f"{label}, {window} days",
                len(chosen),
                (f"{len(chosen)} companies had their first recorded signature in the {window} days before {when}."
                 if key == "deals" else f"{len(chosen)} companies first reached {words} in the {window} days before {when}."),
                ("For Signed, this is the first confidently matched signature known by the review date; a follow-on contract does not count as another first signature. "
                 "A signed discovery counts even while that company's larger follow-on pursuit is open. The snapshot Signed count uses the current primary pursuit's stage. "
                 if key == "deals" else "The date is the first dated stage in the history that meets the line. ")
                + "The budget is not split into this window.",
            )
        )
    return rows


def _program(program: dict, by_id: dict[str, dict], signals: list[dict], review: str, rules: dict) -> list[dict]:
    program_id = program["program_id"]
    name = program["program_name"]
    spend = int(program["spend"])
    owned = [
        row for row in signals
        if row.get("program_id") == program_id and _visible(row, review)
    ]
    minimum = int(rules["min_for_ratio"])
    thin = rules["too_few_label"]
    rows = [
        _row(
            review, program_id, None, "campaign_cost", "Campaign cost", spend, "Known",
            f"The recorded budget for {name} is {money(spend)}.",
            "This is the full amount on file. It is not split by month, and it is not spend inside a 30-day or 330-day window.",
        )
    ]
    touched_by_review = {row["account_id"] for row in owned}
    leads_touched = [account_id for account_id in touched_by_review if by_id.get(account_id, {}).get("lead_on")]
    rows.append(
        _per(
            review, None, "cost_per_lead", "Cost per lead", spend, len(leads_touched), minimum, thin,
            f"The full two-year budget for {name} divided by companies it touched that reached Identified — aware or further.",
            "A company counts once. This is the full budget on file, not spend by this date. This does not show that the program created the lead. A 30-day cost is not shown, because the budget is not split by month.",
            scope=program_id,
        )
    )
    for window in rules["windows"]:
        touched = {
            row["account_id"]
            for row in owned
            if _in_window((row.get("occurred_at") or "")[:10], review, window)
        }
        rows.append(
            _count(
                review,
                window,
                "companies_touched",
                f"Companies touched, {window} days",
                len(touched),
                f"{name} touched {len(touched)} companies in the {window} days before {long_date(review)}.",
                "A touch is a recorded signal for this program in the window. The signal had to have arrived by the review date. A touch is not a sale.",
                scope=program_id,
            )
        )
    return rows


def _pipeline(review: str, priced: list[int], missing_fee: int, open_rows: list[dict]) -> dict:
    total = sum(priced)
    gap = ""
    if missing_fee:
        word = "pursuit has" if missing_fee == 1 else "pursuits have"
        gap = f" {missing_fee} open {word} no fee, so they are left out of the sum."
    return _row(
        review, "firm", None, "pipeline_value", "Pipeline value", total, "Known",
        f"Recorded fees on open pursuits add up to {money(total)}.{gap}",
        "Open pursuits are Qualified, Discovery, Proposal, Verbal win, and Stalled. The fee is the primary opportunity. Stage percentages are not applied. This is not a forecast.",
    )


def _average(review: str, fees: list[int], minimum: int, thin: str) -> dict:
    if len(fees) < minimum:
        return _thin(review, None, "average_deal_size", "Average deal size", thin,
        "The average uses fees for recorded signed agreements on signed companies. There are not enough fees to state it.")
    average = int(round(sum(fees) / len(fees)))
    word = "fee" if len(fees) == 1 else "fees"
    return _row(
        review, "firm", None, "average_deal_size", "Average deal size", average, "Inferred",
        f"The average recorded fee on signed companies is {money(average)}, across {len(fees)} {word}.",
        "Only agreements with a signature known by this review date supply fees. A company with two signed agreements counts twice. A smaller fee, such as a paid discovery, is included here and shown separately below. Unsigned opportunities and missing fees are left out. This is not a forecast.",
    )


def _primary_average(review: str, fees: list[int], goal_min: int, minimum: int, thin: str) -> dict:
    primary = [fee for fee in fees if fee >= goal_min]
    small = [fee for fee in fees if fee < goal_min]
    if small:
        word = "fee is" if len(small) == 1 else "fees are"
        listed = f"{len(small)} signed {word} under {money(goal_min)}. Those smaller fees add up to {money(sum(small))}."
    else:
        listed = f"Among companies at Signed on this date, no fee is under {money(goal_min)}."
    if len(primary) < minimum:
        return _thin(
            review, None, "primary_deal_size", "Primary engagements", thin,
            f"{listed} There are not enough goal-sized fees for a separate average. A fee under {money(goal_min)} is not a goal-sized engagement.",
        )
    average = int(round(sum(primary) / len(primary)))
    word = "fee" if len(primary) == 1 else "fees"
    return _row(
        review, "firm", None, "primary_deal_size", "Primary engagements", average, "Inferred",
        f"The average fee on goal-sized signed agreements is {money(average)}, across {len(primary)} {word}. {listed}",
        f"This line uses companies at Signed on this date. A fee under {money(goal_min)} is not a goal-sized engagement. A paid discovery on a company at Signed stays in the average above and is left out of this one. This is not a forecast.",
    )


def _left_out(review: str, count: int) -> dict:
    if count == 1:
        sentence = "1 opportunity was left out because the company match was only probable."
    else:
        sentence = f"{count} opportunities were left out because the company match was only probable."
    return _row(
        review, "firm", None, "probable_left_out", "Probable matches left out", count, "Known",
        sentence,
        "A probable match stays linked on the company page. It is not used in these counts. This line is the number left out, including zero.",
    )


def _cycle(review: str, cycles: list[int], missing: int, minimum: int, thin: str) -> dict:
    if len(cycles) < minimum:
        return _thin(review, None, "cycle_days", "How long a pursuit took", thin,
                     "The span runs from the first dated stage to the signed date. There are not enough signed companies with both dates.")
    midpoint = _median(cycles)
    gap = ""
    if missing:
        gap = f" {missing} signed companies are missing a date and are left out."
    return _row(
        review, "firm", None, "cycle_days", "How long a pursuit took", midpoint, "Inferred",
        f"The median recorded pursuit is {midpoint} days, across {len(cycles)} signed companies.{gap}",
        "The span runs from the first dated stage to the signed date. Open pursuits are not given a length. This is not a forecast.",
    )


def _return(review: str, fees: list[int], signed: list[dict], budget: int, minimum: int, thin: str) -> dict:
    blank = [row for row in signed if not row["signed_fees"] or row["missing_signed_fees"]]
    if blank:
        return _thin(
            review, None, "fees_versus_budget", "Recorded fees and the marketing budget",
            "At least one signed agreement has no fee on the file, so fees are not compared with the budget.",
            "Fees are compared with the two-year marketing budget only when every signed agreement has a recorded fee. Another fee at the same company does not fill a missing fee. This does not show that marketing produced the fees.",
        )
    if len(signed) < minimum:
        return _thin(review, None, "fees_versus_budget", "Recorded fees and the marketing budget", thin,
                     "Fees are compared with the two-year marketing budget only when at least five companies are signed and every fee is on the file. This does not show that marketing produced the fees.")
    total = sum(fees)
    difference = total - budget
    if difference >= 0:
        compared = f"The difference is {money(difference)}."
    else:
        compared = f"Recorded fees are {money(abs(difference))} below the recorded budget."
    return _row(
        review, "firm", None, "fees_versus_budget", "Recorded fees and the marketing budget", difference, "Inferred",
        f"Recorded fees on signed companies are {money(total)}. The two-year marketing budget is {money(budget)}. {compared}",
        "The budget is the full two-year amount on file, not spend by this date. Signed fees include current clients, referrals, and companies that were not on the target list. This does not show that marketing produced the fees.",
    )


def _per(review, window, key, label, budget: int, count: int, minimum: int, thin: str, sentence: str, detail: str, scope: str = "firm") -> dict:
    if count < minimum:
        return _thin(review, window, key, label, thin, f"{detail} {count} companies is {thin}.", scope=scope)
    amount = int(round(budget / count))
    return _row(review, scope, window, key, label, amount, "Inferred", f"{sentence} The figure is {money(amount)}.", detail)


def _ratio(review, window, key, label, numerator: int, denominator: int, minimum: int, thin: str, sentence: str, detail: str) -> dict:
    if denominator < minimum:
        return _thin(review, window, key, label, thin, f"{detail} The second number is {denominator}, which is {thin}.")
    return _row(review, "firm", window, key, label, numerator, "Inferred", sentence, detail)


def _count(review, window, key, label, count: int, sentence: str, detail: str, scope: str = "firm") -> dict:
    return _row(review, scope, window, key, label, count, "Known", sentence, detail)


def _thin(review, window, key, label, sentence: str, detail: str, scope: str = "firm") -> dict:
    return _row(review, scope, window, key, label, None, "Unknown", sentence, detail)


def _row(review, scope, window, key, label, value, kind, sentence, detail) -> dict:
    return {
        "review_date": review,
        "scope": scope,
        "window_days": window,
        "measure_key": key,
        "label": label,
        "value_num": value,
        "value_text": sentence,
        "kind": kind,
        "detail": detail,
    }


def _visible(row: dict, review: str) -> bool:
    occurred = (row.get("occurred_at") or "")[:10]
    received = (row.get("received_at") or "")[:10]
    return bool(occurred and received and occurred <= review and received <= review)


def _median(values: list[int]) -> int:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return int(round((ordered[mid - 1] + ordered[mid]) / 2))
