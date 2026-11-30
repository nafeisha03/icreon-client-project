"""Stage and trend. Counts and rules, never a weighted forecast."""

from __future__ import annotations

import json

from calder_abm.config_loader import funnel_rank, load_all
from calder_abm.util import days_between, dumps, loads

LOSS_FLOOR = 100


def is_decider(role: str | None, cfg: dict) -> bool:
    if not role:
        return False
    text = role.lower()
    for item in cfg["scenario"]["decision_maker_roles"]:
        if item.lower() in text:
            return True
    return False


def _model(cfg: dict, signal_type: str) -> dict:
    return cfg["signal_by_id"].get(signal_type, {})


def _visible(signal: dict, review: str) -> bool:
    occurred = (signal.get("occurred_at") or "")[:10]
    received = (signal.get("received_at") or "")[:10]
    if not occurred or not received:
        return False
    return occurred <= review and received <= review


def effective_type(signal: dict, cfg: dict) -> str:
    stype = signal.get("signal_type") or ""
    if stype == "meeting_decider" and not is_decider(signal.get("role"), cfg):
        return "meeting_staff"
    return stype


def signal_stage(signal: dict, cfg: dict) -> str | None:
    meta = _model(cfg, effective_type(signal, cfg))
    stage = meta.get("stage")
    if stage in (None, "", "null"):
        return None
    return stage


def _counts(signal: dict, cfg: dict) -> bool:
    if not int(signal.get("counts_for_stage") or 0):
        return False
    meta = _model(cfg, effective_type(signal, cfg))
    return bool(meta.get("counts_for_stage"))


def _resets(signal: dict, cfg: dict) -> bool:
    if signal.get("match_confidence") != "confident":
        return False
    if not _counts(signal, cfg):
        return False
    return bool(_model(cfg, effective_type(signal, cfg)).get("resets_quiet"))


def _is_warning(signal: dict, cfg: dict) -> bool:
    return bool(_model(cfg, effective_type(signal, cfg)).get("warning"))


def _latest(signals: list[dict]) -> dict | None:
    if not signals:
        return None
    return max(signals, key=lambda row: ((row.get("occurred_at") or ""), row.get("signal_id") or 0))


def assess_signals(
    signals: list[dict],
    review: str,
    cfg: dict | None = None,
    *,
    relationship: str = "new",
    on_target_list: bool = True,
    fee: int = 0,
) -> dict:
    """Judge one pursuit from signals that are already in memory."""
    cfg = cfg or load_all()
    rules = cfg["stage_rules"]
    visible = [row for row in signals if _visible(row, review)]
    confident = [row for row in visible if row.get("match_confidence") == "confident"]
    probable = [row for row in visible if row.get("match_confidence") == "probable"]

    def ranking(stage: str | None) -> int:
        return funnel_rank(cfg, stage)

    def best_stage(rows: list[dict]) -> tuple[str, dict | None]:
        best = "Target" if on_target_list or True else "Target"
        best_rank = 0 if on_target_list or True else -1
        # Floor is Target for everyone so the page always has a stage.
        best = "Target"
        best_rank = 0
        holder = None
        terminal = None
        terminal_when = ""
        for row in rows:
            if not _counts(row, cfg):
                continue
            stage = signal_stage(row, cfg)
            if not stage:
                continue
            when = (row.get("occurred_at") or "")[:10]
            if stage in ("Lost", "Signed Agreement"):
                if when >= terminal_when:
                    terminal = (stage, row)
                    terminal_when = when
                continue
            rank = ranking(stage)
            if rank > best_rank:
                best = stage
                best_rank = rank
                holder = row
        if terminal:
            return terminal[0], terminal[1]
        return best, holder

    funnel_stage, key_signal = best_stage(confident)
    probable_stage, _probable_key = best_stage(probable)
    # best_stage treats loss/signed as terminal and hides the funnel.
    # Recover the funnel rank from non-terminal confident signals for gap and stall checks.
    pure_funnel = "Target"
    pure_rank = 0
    pure_key = None
    for row in confident:
        if not _counts(row, cfg):
            continue
        stage = signal_stage(row, cfg)
        if stage in (None, "Lost", "Signed Agreement"):
            continue
        rank = ranking(stage)
        if rank > pure_rank:
            pure_funnel = stage
            pure_rank = rank
            pure_key = row
    if funnel_stage not in ("Lost", "Signed Agreement"):
        pure_funnel = funnel_stage
        pure_key = key_signal
    supporters = [
        row for row in confident
        if _counts(row, cfg) and signal_stage(row, cfg) == pure_funnel
    ]
    if supporters:
        pure_key = _latest(supporters)

    probable_rank = 0
    if probable_stage not in ("Lost", "Signed Agreement"):
        probable_rank = ranking(probable_stage)
    elif probable_stage == "Signed Agreement":
        probable_rank = ranking("Signed Agreement")
    elif probable_stage == "Lost":
        probable_rank = LOSS_FLOOR

    shown = funnel_stage
    resets = [row for row in confident if _resets(row, cfg)]
    if resets:
        last_reset = max((row.get("occurred_at") or "")[:10] for row in resets)
        quiet_days = days_between(last_reset, review)
    else:
        quiet_days = 9999

    stalled = False
    if shown not in ("Lost", "Signed Agreement") and pure_rank >= ranking("Qualified Lead") and quiet_days >= int(rules["stall_quiet_days"]):
        shown = "Stalled"
        stalled = True

    # CRM claim: latest claim, not evidence.
    claims = [row for row in confident if row.get("signal_type") == "crm_stage_claim"]
    claim = _latest(claims)
    claim_stage = ""
    if claim:
        claim_stage = (loads(claim.get("attributes_json")) if isinstance(claim.get("attributes_json"), str) else (claim.get("attributes") or {})).get("crm_stage") or ""
        if not claim_stage:
            claim_stage = (claim.get("attributes") or {}).get("crm_stage") or ""
    claim_rank = ranking(claim_stage) if claim_stage and claim_stage not in ("Lost", "Stalled") else (-1 if claim_stage in ("Lost", "Stalled", "") else ranking(claim_stage))
    compare_rank = pure_rank
    crm_ahead = bool(claim_stage) and claim_rank > compare_rank and shown not in ("Signed Agreement",)
    # A lost or signed outcome is evidence. Don't call the CRM ahead of a recorded result.
    if shown in ("Lost", "Signed Agreement"):
        crm_ahead = False

    probable_higher = probable_rank > compare_rank and shown not in ("Lost", "Signed Agreement")

    facts: dict = {}
    flags = _flags(
        cfg,
        evidence=facts,
        visible=visible,
        confident=confident,
        review=review,
        shown=shown,
        pure_funnel=pure_funnel,
        pure_rank=pure_rank,
        relationship=relationship,
        fee=fee or 0,
        quiet_days=quiet_days,
        stalled=stalled,
        crm_ahead=crm_ahead,
        probable_higher=probable_higher,
        claim_stage=claim_stage,
        key_signal=key_signal if shown not in ("Stalled",) else pure_key,
        pure_key=pure_key,
    )
    flags["has_probable"] = bool(probable)
    flags["funnel_stage"] = pure_funnel

    trend, trend_rule = _trend(cfg, shown, flags, confident, review)
    fails = _confidence_fails(cfg, shown, flags, confident, pure_funnel, pure_key, review)
    confidence, confidence_rules = _apply_confidence(cfg, flags, fails)
    stage_rule = _stage_rule(cfg, shown)
    history = _history(cfg, confident, on_target_list)

    # Evidence for the trace: which rows each decision rests on. No decision above reads this.
    last_step = _latest(resets)
    if shown in ("Lost", "Signed Agreement"):
        stage_rows = [key_signal] if key_signal else []
    else:
        stage_rows = list(supporters)
        if shown == "Stalled" and last_step and last_step not in stage_rows:
            stage_rows.append(last_step)
    trend_rows = _trend_rows(cfg, trend_rule, shown, flags, confident, review, stage_rows, last_step, facts)
    confidence_rows = {
        rule: _confidence_rows(rule, stage_rows, pure_key, facts, probable, claim)
        for rule in (confidence_rules or ["CONF-CLEAR"])
    }
    facts.update({"stage": stage_rows, "last_step": [last_step] if last_step else [], "claim": [claim] if claim else [], "probable": probable})

    return {
        "stage": shown,
        "stage_rule": stage_rule,
        "funnel_stage": pure_funnel,
        "trend": trend,
        "trend_rule": trend_rule,
        "confidence": confidence,
        "confidence_rules": confidence_rules,
        "flags": flags,
        "quiet_days": quiet_days if quiet_days < 9000 else None,
        "history": history,
        "key_date": (pure_key or {}).get("occurred_at"),
        "evidence": {"stage": stage_rows, "trend": trend_rows, "confidence": confidence_rows, "facts": facts},
    }


def _stage_rule(cfg: dict, stage: str) -> str:
    for row in cfg["stage_rules"]["stage_rules"]:
        if row["stage"] == stage and row["id"] != "STG-LAND":
            return row["id"]
    return "STG-TARGET"


def _flags(cfg, evidence: dict | None = None, **kw) -> dict:
    rules = cfg["stage_rules"]
    confident = kw["confident"]
    visible = kw["visible"]
    fee = int(kw["fee"] or 0)
    pure_rank = kw["pure_rank"]

    def attrs(row: dict) -> dict:
        if isinstance(row.get("attributes"), dict):
            return row["attributes"]
        return loads(row.get("attributes_json"))

    def dated(stype: str) -> list[dict]:
        return [row for row in confident if effective_type(row, cfg) == stype or row.get("signal_type") == stype]

    def first_date(rows: list[dict]) -> str:
        if not rows:
            return ""
        return min((row.get("occurred_at") or "")[:10] for row in rows)

    def last_date(rows: list[dict]) -> str:
        if not rows:
            return ""
        return max((row.get("occurred_at") or "")[:10] for row in rows)

    warnings = [row for row in confident if _is_warning(row, cfg)]
    verbals = dated("verbal_yes")
    verbal_date = last_date(verbals)
    later_warnings = [row for row in warnings if verbal_date and (row.get("occurred_at") or "")[:10] > verbal_date]
    toward_types = set(cfg["signal_model"].get("toward_signature") or [])
    warning_after = False
    warning_row = None
    if verbal_date and later_warnings:
        warning_row = _latest(later_warnings)
        wdate = (warning_row.get("occurred_at") or "")[:10]
        moved = [
            row for row in confident
            if (row.get("signal_type") in toward_types)
            and (row.get("occurred_at") or "")[:10] > wdate
        ]
        warning_after = not moved

    open_rows: dict[str, dict] = {}

    def open_check(opened_types: tuple[str, ...], cleared: str, held: str | None = None) -> tuple[bool, str]:
        events = []
        for row in confident:
            stype = row.get("signal_type")
            if stype in opened_types or stype == cleared or stype == held:
                events.append(row)
        if not events:
            return False, ""
        last = _latest(events)
        stype = last.get("signal_type")
        if stype == cleared:
            return False, ""
        if held and stype == held:
            open_rows[cleared] = last
            return True, (last.get("occurred_at") or "")[:10]
        if stype in opened_types:
            open_rows[cleared] = last
            return True, (last.get("occurred_at") or "")[:10]
        return False, ""

    conflict_open, conflict_date = open_check(("conflict_opened", "conflict_open"), "conflict_cleared", "conflict_open")
    # The opened date is the first structured check, not a later "still open" note.
    conflict_opened_date = first_date(dated("conflict_opened")) or conflict_date
    acceptance_open, acceptance_date = open_check(("acceptance_opened", "acceptance_held"), "acceptance_cleared", "acceptance_held")
    independence_open, _ind_date = open_check(("independence_opened",), "independence_cleared")
    blocked = dated("independence_blocked")
    block_date = last_date(blocked)
    if blocked:
        independence_open = False

    losses = [row for row in confident if row.get("signal_type") in set(cfg["signal_model"]["loss_types"])]
    loss = _latest(losses)
    loss_reason = ""
    loss_date = ""
    if loss:
        loss_date = (loss.get("occurred_at") or "")[:10]
        loss_reason = str(attrs(loss).get("loss_reason") or attrs(loss).get("detail") or "").strip()
    missing_loss_reason = kw["shown"] == "Lost" and not loss_reason

    quote_needed = fee >= int(rules["second_quote_fee"]) and (
        kw["shown"] in ("Proposal / RFP", "Verbal Commitment") or pure_rank >= funnel_rank(cfg, "Proposal / RFP")
    )
    # A stalled or lost proposal-stage deal can still have needed a quote; the open question is for live proposal/verbal.
    if kw["shown"] in ("Lost", "Signed Agreement", "Stalled"):
        quote_open = False
    else:
        quote_open = quote_needed and not dated("second_quote_received") and pure_rank >= funnel_rank(cfg, "Proposal / RFP")

    legal = dated("legal_review")
    proposals = dated("proposal_sent")
    decider_rows = [row for row in confident if is_decider(row.get("role"), cfg)]
    no_decider = pure_rank >= funnel_rank(cfg, "Qualified Lead") and not decider_rows and kw["shown"] not in ("Lost", "Signed Agreement")
    gc_rows = [row for row in confident if row.get("role") and "general counsel" in row["role"].lower()]
    person_row = _latest(decider_rows) or _latest([row for row in confident if row.get("person_name")])
    meetings = [
        row for row in confident
        if (row.get("signal_type") or "").find("meeting") >= 0 or "meeting" in (row.get("signal_type") or "")
    ]
    contracting = dated("contracting_delay")
    champion = dated("champion_left")
    referrals = dated("referral_received")

    if evidence is not None:
        # The rows behind each fact below, for the trace. Nothing here changes a flag.
        evidence.update(
            {
                "warning": [warning_row] if warning_row else [],
                "warnings": warnings,
                "verbal": verbals,
                "legal": legal,
                "proposal": proposals,
                "blocked": blocked,
                "loss": [loss] if loss else [],
                "conflict": [open_rows["conflict_cleared"]] if conflict_open and open_rows.get("conflict_cleared") else [],
                "acceptance": [open_rows["acceptance_cleared"]] if acceptance_open and open_rows.get("acceptance_cleared") else [],
                "contracting": contracting,
                "champion": champion,
                "deciders": decider_rows,
                "quote_received": dated("second_quote_received"),
                "referral": referrals,
            }
        )

    insufficient_reason = ""
    if kw["crm_ahead"]:
        insufficient_reason = "The CRM stage is ahead of the evidence."
    elif kw["probable_higher"]:
        insufficient_reason = "A later stage rests only on a probable match."

    return {
        "independence_blocked": bool(blocked),
        "independence_open": independence_open,
        "conflict_open": conflict_open and kw["shown"] not in ("Lost", "Signed Agreement"),
        "acceptance_open": acceptance_open and kw["shown"] not in ("Lost", "Signed Agreement"),
        "second_quote_open": quote_open,
        "champion_left": bool(champion),
        "crm_ahead": kw["crm_ahead"],
        "probable_higher": kw["probable_higher"],
        "no_decider": no_decider,
        "warning_after_verbal": warning_after and kw["shown"] == "Verbal Commitment",
        "missing_loss_reason": missing_loss_reason,
        "legal_review": bool(legal) and kw["shown"] == "Proposal / RFP",
        "contracting_delay": bool(contracting) and kw["shown"] == "Verbal Commitment",
        "stalled_quiet": kw["stalled"],
        "fee": fee,
        "quiet_days": kw["quiet_days"] if kw["quiet_days"] < 9000 else 0,
        "warning_label": _model(cfg, (warning_row or {}).get("signal_type") or "").get("label") or "A warning",
        "warning_date": (warning_row.get("occurred_at") or "")[:10] if warning_row else "",
        "warning_type": (warning_row or {}).get("signal_type") or "",
        "verbal_date": verbal_date,
        "proposal_date": last_date(proposals),
        "legal_date": last_date(legal),
        "block_date": block_date,
        "loss_date": loss_date,
        "loss_reason": loss_reason,
        "conflict_date": conflict_date,
        "conflict_opened_date": conflict_opened_date,
        "acceptance_date": acceptance_date,
        "left_date": last_date(champion),
        "qualified_date": first_date(
            [row for row in confident if signal_stage(row, cfg) == "Qualified Lead" and _counts(row, cfg)]
        ),
        "last_meeting_date": last_date(meetings),
        "signed_date": last_date(dated("agreement_signed")),
        "referral_date": first_date(referrals),
        "gc_name": ( _latest(gc_rows) or {}).get("person_name") or "the General Counsel",
        "person": (person_row or {}).get("person_name") or "the right person",
        "person_role": (person_row or {}).get("role") or "",
        "insufficient_reason": insufficient_reason,
        "crm_stage": kw["claim_stage"],
        "relationship": kw["relationship"],
        "recent_positive": _recent_positive(cfg, confident, kw["review"]),
        "recent_warning": _recent_warning(cfg, warnings, kw["review"]),
    }


def _recent_positive_rows(cfg, confident, review: str) -> list[dict]:
    window = int(cfg["stage_rules"]["progress_recent_days"])
    rows = []
    for row in confident:
        if not _resets(row, cfg):
            continue
        when = (row.get("occurred_at") or "")[:10]
        if when and 0 <= days_between(when, review) <= window:
            # A loss is not a forward step.
            if row.get("signal_type") in set(cfg["signal_model"]["loss_types"]):
                continue
            rows.append(row)
    return rows


def _recent_positive(cfg, confident, review: str) -> bool:
    return bool(_recent_positive_rows(cfg, confident, review))


def _recent_warning_rows(cfg, warnings, review: str) -> list[dict]:
    window = int(cfg["stage_rules"]["slowing_window_days"])
    rows = []
    for row in warnings:
        when = (row.get("occurred_at") or "")[:10]
        if when and 0 <= days_between(when, review) <= window:
            rows.append(row)
    return rows


def _recent_warning(cfg, warnings, review: str) -> bool:
    return bool(_recent_warning_rows(cfg, warnings, review))


def _steady_rows(cfg, confident, review: str) -> list[dict]:
    window = int(cfg["stage_rules"]["steady_window_days"])
    return [
        row for row in confident
        if (row.get("occurred_at") or "")[:10]
        and 0 <= days_between((row.get("occurred_at") or "")[:10], review) <= window
        and _counts(row, cfg)
    ]


def _trend(cfg, shown, flags, confident, review) -> tuple[str, str]:
    if shown in ("Signed Agreement", "Lost"):
        return "Steady", "TRD-STEADY"
    if shown == "Stalled" or flags["stalled_quiet"]:
        return "Stalled", "TRD-STALLED"
    if flags["warning_after_verbal"]:
        return "Slowing", "TRD-WARNING"
    if flags["recent_positive"] and not flags["recent_warning"]:
        return "Progressing", "TRD-PROGRESSING"
    if flags["recent_warning"] or flags["conflict_open"] or flags["acceptance_open"]:
        return "Slowing", "TRD-SLOWING"
    if _steady_rows(cfg, confident, review):
        return "Steady", "TRD-STEADY"
    return "Unclear", "TRD-UNCLEAR"


def _trend_rows(cfg, rule: str, shown: str, flags: dict, confident, review: str, stage_rows, last_step, facts: dict) -> list[dict]:
    """The rows behind the trend rule that fired, following the same branches as _trend."""
    if shown in ("Signed Agreement", "Lost"):
        return list(stage_rows)
    if rule == "TRD-STALLED":
        return [last_step] if last_step else []
    if rule == "TRD-WARNING":
        verbal = _latest(facts.get("verbal") or [])
        return list(facts.get("warning") or []) + ([verbal] if verbal else [])
    if rule == "TRD-PROGRESSING":
        return _recent_positive_rows(cfg, confident, review)
    if rule == "TRD-SLOWING":
        rows = _recent_warning_rows(cfg, facts.get("warnings") or [], review)
        if flags["conflict_open"]:
            rows += facts.get("conflict") or []
        if flags["acceptance_open"]:
            rows += facts.get("acceptance") or []
        return rows
    if rule == "TRD-STEADY":
        return _steady_rows(cfg, confident, review)
    return []


def _confidence_rows(rule: str, stage_rows, pure_key, facts: dict, probable, claim) -> list[dict]:
    """The rows behind each confidence check that lowered confidence. Absences return no row."""
    if rule == "CONF-RECENT":
        return [pure_key] if pure_key else []
    if rule in ("CONF-CORROBORATED", "CONF-STRUCTURED", "CONF-GAPS", "CONF-CLEAR"):
        return list(stage_rows)
    if rule in ("CONF-IDENTITY", "INS-PROBABLE"):
        return list(probable)
    if rule == "CONF-WARNING":
        return list(facts.get("warning") or [])
    if rule == "INS-CONFLICT":
        return [claim] if claim else []
    return []


def _apply_confidence(cfg, flags, fails: list[str]) -> tuple[str, list[str]]:
    rules = cfg["stage_rules"]
    if flags["crm_ahead"]:
        extra = ["INS-CONFLICT"]
        if flags["probable_higher"] and "INS-PROBABLE" not in extra:
            extra.append("INS-PROBABLE")
        return rules["insufficient_label"], extra + [row for row in fails if not row.startswith("INS-")]
    if flags["probable_higher"]:
        return rules["insufficient_label"], ["INS-PROBABLE"] + [row for row in fails if not row.startswith("INS-")]
    levels = rules["confidence_levels"]
    dropped = min(len(fails), len(levels) - 1)
    return levels[dropped], fails


def run(conn, review: str) -> None:
    """Write account_assessments and stage_history for one review date."""
    cfg = load_all()
    sync_opportunities(conn)
    accounts = [dict(row) for row in conn.execute("SELECT * FROM accounts")]
    signals = [dict(row) for row in conn.execute("SELECT * FROM signals WHERE account_id IS NOT NULL")]
    by_account: dict[str, list[dict]] = {}
    for row in signals:
        row["attributes"] = loads(row.get("attributes_json"))
        by_account.setdefault(row["account_id"], []).append(row)
    opps = [dict(row) for row in conn.execute("SELECT * FROM opportunities")]
    by_opp: dict[str, list[dict]] = {}
    for row in opps:
        by_opp.setdefault(row["account_id"], []).append(row)
    from calder_abm.opportunity_view import load_revisions

    revisions = load_revisions(conn)

    assessments = []
    history_rows = []
    evidence_rows = []
    for account in accounts:
        rows = by_account.get(account["account_id"], [])
        account_opps = by_opp.get(account["account_id"], [])
        result, primary_opp, note, land = _rollup(cfg, account, rows, account_opps, review, revisions)
        flags = result["flags"]
        flags["land_and_expand"] = land
        flags["signed_note"] = note
        assessments.append(
            {
                "account_id": account["account_id"],
                "review_date": review,
                "stage": result["stage"],
                "stage_rule": "STG-LAND" if land and result["stage"] not in ("Signed Agreement",) else result["stage_rule"],
                "trend": result["trend"],
                "trend_rule": result["trend_rule"],
                "confidence": result["confidence"],
                "confidence_rules": json.dumps(result["confidence_rules"]),
                "attention": None,
                "primary_opportunity_id": primary_opp,
                "land_expand_note": note,
                "flags_json": dumps(flags),
                "quiet_days": result["quiet_days"],
            }
        )
        stage_rule_shown = "STG-LAND" if land and result["stage"] not in ("Signed Agreement",) else result["stage_rule"]
        evidence_rows += _evidence_rows(account["account_id"], review, result, stage_rule_shown)
        for step in result["history"]:
            history_rows.append(
                {
                    "account_id": account["account_id"],
                    "review_date": review,
                    "occurred_at": step.get("occurred_at") or None,
                    "stage": step["stage"],
                    "rule_id": step.get("rule_id"),
                }
            )
        if result["stage"] not in {step["stage"] for step in result["history"]}:
            history_rows.append(
                {
                    "account_id": account["account_id"],
                    "review_date": review,
                    "occurred_at": review,
                    "stage": result["stage"],
                    "rule_id": result["stage_rule"],
                }
            )
    from calder_abm.db import insert_many

    insert_many(conn, "account_assessments", assessments)
    insert_many(conn, "stage_history", history_rows)
    insert_many(conn, "decision_evidence", evidence_rows)


def _evidence_rows(account_id: str, review: str, result: dict, stage_rule: str) -> list[dict]:
    """One row per record a decision rests on. A decision that rests on no record gets one row with no signal."""
    evidence = result.get("evidence") or {}
    out = []

    def add(decision: str, rule: str, rows, keep_empty: bool) -> None:
        seen = set()
        for row in rows or []:
            signal_id = (row or {}).get("signal_id")
            if signal_id and signal_id not in seen:
                seen.add(signal_id)
                out.append({"account_id": account_id, "review_date": review, "decision": decision, "rule_id": rule, "signal_id": signal_id})
        if not seen and keep_empty:
            out.append({"account_id": account_id, "review_date": review, "decision": decision, "rule_id": rule, "signal_id": None})

    add("stage", stage_rule, evidence.get("stage"), True)
    add("trend", result["trend_rule"], evidence.get("trend"), True)
    for rule, rows in (evidence.get("confidence") or {}).items():
        add("confidence", rule, rows, True)
    for key, rows in (evidence.get("facts") or {}).items():
        if key in ("warnings", "deciders", "probable"):
            continue
        add("fact", key, rows, False)
    return out


def sync_opportunities(conn) -> None:
    existing = conn.execute("SELECT COUNT(*) AS n FROM opportunities").fetchone()["n"]
    if existing:
        return
    rows = conn.execute(
        """
        SELECT r.*, m.account_id
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'opportunity' AND m.account_id IS NOT NULL
        """
    ).fetchall()
    grouped: dict[str, dict] = {}
    missing_ids = []
    for row in rows:
        row = dict(row)
        opp_id = row.get("opportunity_id") or ""
        if not opp_id:
            missing_ids.append(row)
            continue
        attrs = loads(row.get("attributes_json"))
        slot = grouped.get(opp_id)
        occurred = (row.get("occurred_at") or "")[:10]
        fee = _int_fee(attrs.get("fee") or row.get("fee"))
        if slot is None:
            grouped[opp_id] = {
                "opportunity_id": opp_id,
                "account_id": row["account_id"],
                "opportunity_name": attrs.get("opportunity_name") or "AI assurance",
                "fee": fee,
                "contract_type": attrs.get("contract_type") or "",
                "practice": attrs.get("practice") or "AI Assurance",
                "opened_at": occurred,
            }
        else:
            if occurred and (not slot["opened_at"] or occurred < slot["opened_at"]):
                slot["opened_at"] = occurred
            if fee:
                slot["fee"] = fee
            if attrs.get("contract_type"):
                slot["contract_type"] = attrs["contract_type"]
            if attrs.get("opportunity_name"):
                slot["opportunity_name"] = attrs["opportunity_name"]
    if grouped:
        from calder_abm.db import insert_many

        insert_many(conn, "opportunities", list(grouped.values()))
    _log_unknown_deal_ids(conn, set(grouped))
    if missing_ids:
        from calder_abm.db import insert_many

        start = conn.execute("SELECT COALESCE(MAX(issue_id), 0) FROM data_quality_issues").fetchone()[0]
        issues = []
        for offset, row in enumerate(missing_ids, start=1):
            issues.append(
                {
                    "issue_id": start + offset,
                    "raw_id": row.get("raw_id"),
                    "record_id": row.get("record_id"),
                    "issue_code": "MISSING_OPPORTUNITY_ID",
                    "severity": "note",
                    "detail": "A deal row has no opportunity id. It was not added to the opportunity list, and no id was invented.",
                    "source_file": row.get("source_file"),
                    "occurred_at": row.get("occurred_at"),
                }
            )
        insert_many(conn, "data_quality_issues", issues)


def _log_unknown_deal_ids(conn, known: set[str]) -> None:
    """A record that names a deal id the deal file does not have is kept as written and logged, once per record."""
    from calder_abm.db import insert_many

    rows = conn.execute(
        """
        SELECT r.record_id, r.raw_id, r.source_file, r.occurred_at, r.opportunity_id
        FROM records r
        WHERE r.opportunity_id IS NOT NULL AND r.opportunity_id != ''
        ORDER BY r.record_id
        """
    ).fetchall()
    orphans = [dict(row) for row in rows if row["opportunity_id"] not in known]
    if not orphans:
        return
    start = conn.execute("SELECT COALESCE(MAX(issue_id), 0) FROM data_quality_issues").fetchone()[0]
    issues = []
    for offset, row in enumerate(orphans, start=1):
        issues.append(
            {
                "issue_id": start + offset,
                "raw_id": row.get("raw_id"),
                "record_id": row["record_id"],
                "issue_code": "UNKNOWN_OPPORTUNITY_ID",
                "severity": "note",
                "detail": f"The record names deal {row['opportunity_id']}, which is not in the deal file. The record is kept and the id is shown as written.",
                "source_file": row.get("source_file"),
                "occurred_at": row.get("occurred_at"),
            }
        )
    insert_many(conn, "data_quality_issues", issues)


def _int_fee(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _rollup(cfg, account, signals, opps, review: str, revisions: dict | None = None):
    from calder_abm.opportunity_view import fee_as_of
    from calder_abm.text import fee_text
    from calder_abm.util import long_date

    revisions = revisions or {}

    relationship = account.get("relationship") or "new"
    on_list = bool(account.get("on_target_list"))
    goal_min = int(cfg["scenario"]["goal"]["goal_sized_min_fee"])

    def tagged(opp_id: str, multi: bool) -> list[dict]:
        if not multi:
            return signals
        return [row for row in signals if not row.get("opportunity_id") or row.get("opportunity_id") == opp_id]

    live_opps = []
    for opp in opps:
        bucket = tagged(opp["opportunity_id"], len(opps) > 1)
        own = [row for row in bucket if row.get("opportunity_id") == opp["opportunity_id"] and _visible(row, review)]
        if not own:
            continue
        known_fee = fee_as_of(revisions.get(opp["opportunity_id"], []), review)
        result = assess_signals(
            bucket,
            review,
            cfg,
            relationship=relationship,
            on_target_list=on_list,
            fee=known_fee or 0,
        )
        live_opps.append((opp, result))

    if not live_opps:
        result = assess_signals(
            signals,
            review,
            cfg,
            relationship=relationship,
            on_target_list=on_list,
            fee=0,
        )
        return result, None, "", False

    signed = [(opp, result) for opp, result in live_opps if result["stage"] == "Signed Agreement"]
    lost = [(opp, result) for opp, result in live_opps if result["stage"] == "Lost"]
    open_ones = [(opp, result) for opp, result in live_opps if result["stage"] not in ("Signed Agreement", "Lost")]

    def known_fee_of(opp) -> int | None:
        return fee_as_of(revisions.get(opp["opportunity_id"], []), review)

    def known_fees(pairs) -> list[int]:
        amounts = []
        for opp, _result in pairs:
            amount = known_fee_of(opp)
            if amount is not None:
                amounts.append(amount)
        return amounts

    def signed_bits(pairs) -> str:
        parts = []
        for opp, result in pairs:
            when = result["flags"].get("signed_date") or opp.get("opened_at")
            amount = fee_text(known_fee_of(opp))
            label = opp.get("opportunity_name") or "an engagement"
            parts.append(f"{label} for {amount} was signed on {long_date(when)}.")
        return " ".join(parts)

    note = ""
    land = len(live_opps) > 1
    prefix = ""
    if not on_list:
        prefix = f"{account['account_name']} was not on the original target list. "
    if open_ones:
        primary_opp, primary = max(open_ones, key=lambda pair: (funnel_rank(cfg, pair[1]["funnel_stage"]), pair[1]["flags"].get("signed_date") or ""))
        if signed:
            note = prefix + signed_bits(signed) + " The stage shown is the open pursuit."
            if any(amount < goal_min for amount in known_fees(signed)):
                note += " The smaller discovery is not the goal-sized engagement."
        elif not on_list:
            note = prefix.strip()
        return primary, primary_opp["opportunity_id"], note, land and bool(signed or not on_list)
    if signed:
        primary_opp, primary = signed[-1]
        note = prefix + signed_bits(signed)
        fees = known_fees(signed)
        if any(fee < goal_min for fee in fees) and any(fee >= goal_min for fee in fees):
            note += " The smaller fee is not the goal-sized engagement. The larger one is."
        return primary, primary_opp["opportunity_id"], note.strip(), land
    primary_opp, primary = lost[-1]
    if not on_list:
        note = prefix.strip()
    return primary, primary_opp["opportunity_id"], note, False


def _history(cfg, confident, on_target_list: bool) -> list[dict]:
    history = []
    current = "Target"
    current_rank = 0
    ordered = sorted(confident, key=lambda row: ((row.get("occurred_at") or ""), row.get("signal_id") or 0))
    for row in ordered:
        if not _counts(row, cfg):
            continue
        stage = signal_stage(row, cfg)
        if not stage:
            continue
        if stage in ("Lost", "Signed Agreement"):
            history.append({"occurred_at": (row.get("occurred_at") or "")[:10], "stage": stage, "rule_id": _stage_rule(cfg, stage)})
            current = stage
            continue
        rank = funnel_rank(cfg, stage)
        if rank > current_rank:
            current = stage
            current_rank = rank
            history.append({"occurred_at": (row.get("occurred_at") or "")[:10], "stage": stage, "rule_id": _stage_rule(cfg, stage)})
    if not history and on_target_list:
        history.append({"occurred_at": "", "stage": "Target", "rule_id": "STG-TARGET"})
    return history


def _confidence_fails(cfg, shown, flags, confident, pure_funnel, pure_key, review: str) -> list[str]:
    """Separated so the review date is in scope. Called from assess_signals before _confidence."""
    fails = []
    rank = funnel_rank(cfg, pure_funnel)
    skip_recent = shown in ("Target", "Signed Agreement", "Lost") or pure_funnel == "Target"
    if not skip_recent and pure_key:
        window = int(cfg["stage_rules"]["confidence_recent_days"])
        when = (pure_key.get("occurred_at") or "")[:10]
        if not when or days_between(when, review) > window:
            fails.append("CONF-RECENT")
    elif not skip_recent and not pure_key:
        fails.append("CONF-RECENT")
    if rank >= funnel_rank(cfg, "Qualified Lead") and shown not in ("Lost",):
        sources = {
            row.get("source_file")
            for row in confident
            if signal_stage(row, cfg) == pure_funnel and _counts(row, cfg)
        }
        if len(sources) < 2:
            fails.append("CONF-CORROBORATED")
        structured = [
            row for row in confident
            if signal_stage(row, cfg) == pure_funnel and _counts(row, cfg) and row.get("source_file") != "notes.csv"
        ]
        if not structured:
            fails.append("CONF-STRUCTURED")
    if rank >= funnel_rank(cfg, "Proposal / RFP"):
        earlier = [
            row for row in confident
            if _counts(row, cfg) and signal_stage(row, cfg) in ("Qualified Lead", "Active Conversation")
        ]
        if not earlier:
            fails.append("CONF-GAPS")
    if flags["no_decider"]:
        fails.append("CONF-DECIDER")
    if any(row.get("match_confidence") == "probable" for row in confident) or flags["probable_higher"]:
        # Probable rows are not in `confident`. Look at the flag and at any probable evidence already judged.
        pass
    if flags["probable_higher"] or flags.get("has_probable"):
        fails.append("CONF-IDENTITY")
    if flags["warning_after_verbal"]:
        fails.append("CONF-WARNING")
    return fails
