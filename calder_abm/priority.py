"""Explainable fit and priority. Rules live in config. The score is not a probability."""

from __future__ import annotations

from calder_abm.config_loader import display_stage, load_all
from calder_abm.db import insert_many
from calder_abm.text import inferred_sentence, unknown_sentence
from calder_abm.util import add_days, dumps, loads, money


def run(conn, review: str) -> None:
    cfg = load_all()
    rules = cfg["priority_rules"]
    icp = cfg["icp"]
    accounts = {row["account_id"]: dict(row) for row in conn.execute("SELECT * FROM accounts")}
    assessments = [dict(row) for row in conn.execute("SELECT * FROM account_assessments WHERE review_date = ?", (review,))]
    fees = _fees(conn, review)
    windows = _windows(conn, review, int(rules["recent_days"]), int(rules["long_days"]), set(rules["qualifying_meetings"]))
    people = _people(conn)
    statements = []
    for assessment in assessments:
        account = accounts[assessment["account_id"]]
        flags = loads(assessment["flags_json"])
        # The stage flag can carry a fee from a later record. Use only a fee known on this date.
        fee = fees.get(assessment["account_id"], 0)
        recent, longer = windows.get(assessment["account_id"], (0, 0))
        named, deciders = people.get(assessment["account_id"], (0, 0))
        profile, fit_id, fit_label, fit_text = _fit(icp, account, fee)
        components = _components(rules, assessment, account, flags, fee, recent, longer, fit_id)
        score = max(0, min(100, sum(item["points"] for item in components)))
        band_id, band, band_text = _band(rules, assessment["stage"], score)
        payload = {
            "score": score,
            "band": band,
            "band_id": band_id,
            "disclaimer": rules["disclaimer"],
            "icp_fit": fit_label,
            "icp_id": fit_id,
            "icp_text": fit_text,
            "components": components,
            "profile": profile,
            "named_people": named,
            "deciders": deciders,
        }
        conn.execute(
            """
            UPDATE account_assessments
            SET priority_score = ?, priority_band = ?, icp_fit = ?, priority_json = ?
            WHERE assessment_id = ?
            """,
            (score, band, fit_label, dumps(payload), assessment["assessment_id"]),
        )
        statements.extend(_statements(assessment, account, review, payload, band_text, icp["cycle_note"]))
    insert_many(conn, "statements", statements)


def _fit(icp: dict, account: dict, fee: int) -> tuple[list[dict], str, str, str]:
    values = {
        "annual_revenue": account.get("annual_revenue"),
        "employee_count": account.get("employee_count"),
        "industry": account.get("industry") or "",
        "geography": account.get("geography") or "",
        "tech_budget": account.get("tech_budget"),
        "company_size": account.get("company_size") or "",
        "potential_fee": fee or None,
    }
    profile = []
    misses = []
    unknowns = []
    for criterion in icp["criteria"]:
        raw = values.get(criterion["field"])
        blank = raw is None or raw == ""
        if criterion["field"] == "potential_fee" and not fee:
            blank = True
        if blank:
            if criterion.get("skip_if_blank"):
                continue
            unknowns.append(criterion["label"])
            profile.append(
                {
                    "id": criterion["id"],
                    "result": "unknown",
                    "text": f"{criterion['label']} is not on the file.",
                }
            )
            continue
        met = _meets(criterion, raw)
        if met:
            profile.append(
                {
                    "id": criterion["id"],
                    "result": "met",
                    "text": f"{criterion['label']} meets the profile ({_show(criterion, raw)}).",
                }
            )
        else:
            misses.append(criterion["label"])
            profile.append(
                {
                    "id": criterion["id"],
                    "result": "missed",
                    "text": f"{criterion['label']} is outside the profile ({_show(criterion, raw)}).",
                }
            )
    known = len(profile) - len(unknowns)
    fits = icp["fits"]
    if known < int(icp["min_known"]):
        chosen = fits["thin"]
        text = "Not enough of the profile is on the file to judge the fit. The company stays in the book."
    elif len(misses) >= int(icp["outside_misses"]):
        chosen = fits["outside"]
        text = (
            "Outside the profile on "
            + ", ".join(misses)
            + ". This does not remove the company or close the pursuit."
        )
    elif not misses and not unknowns:
        chosen = fits["strong"]
        text = "Strong fit. The profile fields on the file meet the written criteria."
    else:
        chosen = fits["partial"]
        text = "Partial fit. A field is missing or off the profile. The company stays in the book."
    return profile, chosen["id"], chosen["label"], text


def _meets(criterion: dict, raw) -> bool:
    if "min" in criterion:
        try:
            return float(raw) >= float(criterion["min"])
        except (TypeError, ValueError):
            return False
    allowed = {item.lower() for item in criterion.get("any_of") or []}
    return str(raw).strip().lower() in allowed


def _show(criterion: dict, raw) -> str:
    if criterion["field"] in {"annual_revenue", "tech_budget", "potential_fee"}:
        return money(raw)
    return str(raw)


def _components(rules, assessment, account, flags, fee, recent, longer, fit_id: str) -> list[dict]:
    stage = assessment["stage"]
    label = display_stage(load_all(), stage)
    items = [
        {
            "id": "PRI-STAGE",
            "points": int(rules["stage_points"].get(stage, 0)),
            "text": f"The stage on this date is {label}.",
        }
    ]
    if fee:
        for band in rules["fee_bands"]:
            if fee >= int(band["min"]):
                items.append({"id": band["id"], "points": int(band["points"]), "text": band["text"].format(fee=money(fee))})
                break
    else:
        items.append({"id": "PRI-FEE-NONE", "points": 0, "text": "No fee is on the file."})
    if recent:
        items.append(
            {
                "id": "PRI-RECENT",
                "points": int(rules["recent_meeting_points"]),
                "text": rules["recent_meeting_text"],
            }
        )
    elif longer and not recent:
        items.append({"id": "PRI-LONG", "points": int(rules["long_quiet_points"]), "text": rules["long_quiet_text"]})
    known_fields = 0
    for field in rules["profile_fields"]:
        value = account.get(field)
        if value not in (None, "", 0):
            known_fields += 1
    if known_fields:
        items.append(
            {
                "id": "PRI-COMPLETE",
                "points": known_fields * int(rules["completeness_points_each"]),
                "text": f"{known_fields} profile fields are on the target list.",
            }
        )
    fit_key = {
        "ICP-STRONG": "strong",
        "ICP-PARTIAL": "partial",
        "ICP-OUTSIDE": "outside",
        "ICP-THIN": "thin",
    }.get(fit_id, "thin")
    items.append(
        {
            "id": "PRI-ICP",
            "points": int(rules["icp_points"][fit_key]),
            "text": "The profile adds these points. A miss does not zero the score.",
        }
    )
    if account.get("relationship") == "current" and stage in set(rules["expand_stages"]):
        items.append(
            {
                "id": "PRI-EXPAND",
                "points": int(rules["expand_points"]),
                "text": "This is a current client with a live pursuit, so a further service is possible.",
            }
        )
    for risk in rules["risks"]:
        if flags.get(risk["flag"]):
            items.append({"id": risk["id"], "points": int(risk["points"]), "text": risk["text"]})
    return items


def _band(rules, stage: str, score: int) -> tuple[str, str, str]:
    for override in rules["overrides"]:
        if override["stage"] == stage:
            return override["id"], override["band"], override["text"]
    for band in rules["bands"]:
        if score >= int(band["min"]):
            return band["id"], band["label"], f"The attention points are {score}, so the band is {band['label']}."
    last = rules["bands"][-1]
    return last["id"], last["label"], f"The attention points are {score}."


def _statements(assessment, account, review, payload, band_text, cycle_note) -> list[dict]:
    account_id = assessment["account_id"]
    rows = [
        {
            "account_id": account_id,
            "review_date": review,
            "kind": "INFERRED",
            "rule_id": payload["band_id"],
            "text": inferred_sentence(payload["band_id"], f"{band_text} {payload['disclaimer']}"),
            "citation": payload["band_id"],
        },
        {
            "account_id": account_id,
            "review_date": review,
            "kind": "INFERRED",
            "rule_id": payload["icp_id"],
            "text": inferred_sentence(payload["icp_id"], f"{payload['icp_text']} {cycle_note}"),
            "citation": payload["icp_id"],
        },
        {
            "account_id": account_id,
            "review_date": review,
            "kind": "KNOWN",
            "rule_id": None,
            "text": _people_sentence(payload["named_people"], payload["deciders"]),
            "citation": None,
        },
        {
            "account_id": account_id,
            "review_date": review,
            "kind": "UNKNOWN",
            "rule_id": "UNK-ORG",
            "text": unknown_sentence("UNK-ORG", "Reporting lines inside this company are not on the file. They are not estimated."),
            "citation": "UNK-ORG",
        },
    ]
    for item in payload["profile"]:
        if item["result"] != "unknown":
            continue
        rows.append(
            {
                "account_id": account_id,
                "review_date": review,
                "kind": "UNKNOWN",
                "rule_id": "UNK-PROFILE",
                "text": unknown_sentence("UNK-PROFILE", item["text"]),
                "citation": item["id"],
            }
        )
    return rows


def _people_sentence(named: int, deciders: int) -> str:
    if not named:
        return "Known. No people are named on the file."
    person = "person is" if named == 1 else "people are"
    decider = "is a decision maker" if deciders == 1 else "are decision makers"
    return f"Known. {named} {person} named. {deciders} {decider} on the record."


def _fees(conn, review: str) -> dict[str, int]:
    """Highest fee on a confident opportunity record known by this review date.

    The opportunities table is the latest master, so a later fee must not
    raise an earlier score. A fee counts only when that record had happened
    and had arrived on or before the review date.
    """
    latest: dict[tuple[str, str], tuple[str, str, str, int]] = {}
    for row in conn.execute(
        """
        SELECT r.record_id, r.opportunity_id, r.occurred_at, r.received_at, r.attributes_json,
               m.account_id
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'opportunity' AND m.account_id IS NOT NULL
          AND m.confidence = 'confident'
          AND r.opportunity_id IS NOT NULL AND r.opportunity_id != ''
        """
    ):
        occurred = (row["occurred_at"] or "")[:10]
        received = (row["received_at"] or "")[:10]
        if not occurred or not received or occurred > review or received > review:
            continue
        raw_fee = loads(row["attributes_json"]).get("fee")
        if raw_fee is None or str(raw_fee).strip() == "":
            continue
        try:
            fee = int(float(raw_fee))
        except (TypeError, ValueError, OverflowError):
            continue
        if fee < 0:
            continue
        key = (row["account_id"], row["opportunity_id"])
        stamp = (occurred, received, str(row["record_id"]))
        previous = latest.get(key)
        if previous is None or stamp >= previous[:3]:
            latest[key] = (*stamp, fee)
    fees: dict[str, int] = {}
    for (account_id, _opportunity_id), item in latest.items():
        fee = item[3]
        if fee > fees.get(account_id, 0):
            fees[account_id] = fee
    return fees


def _windows(conn, review: str, recent_days: int, long_days: int, meetings: set[str]) -> dict[str, tuple[int, int]]:
    recent_start = add_days(review, -recent_days)
    long_start = add_days(review, -long_days)
    counts: dict[str, list] = {}
    for row in conn.execute(
        """
        SELECT account_id, signal_type, occurred_at, received_at, match_confidence
        FROM signals WHERE account_id IS NOT NULL
        """
    ):
        occurred = (row["occurred_at"] or "")[:10]
        received = (row["received_at"] or "")[:10]
        if not occurred or not received or occurred > review or received > review:
            continue
        if row["match_confidence"] != "confident":
            continue
        if row["signal_type"] not in meetings:
            continue
        bucket = counts.setdefault(row["account_id"], [0, 0])
        if occurred > recent_start:
            bucket[0] += 1
        if occurred > long_start:
            bucket[1] += 1
    return {key: (value[0], value[1]) for key, value in counts.items()}


def _people(conn) -> dict[str, tuple[int, int]]:
    counts: dict[str, list] = {}
    for row in conn.execute("SELECT account_id, decision_maker FROM contacts"):
        bucket = counts.setdefault(row["account_id"], [0, 0])
        bucket[0] += 1
        bucket[1] += int(row["decision_maker"] or 0)
    return {key: (value[0], value[1]) for key, value in counts.items()}
