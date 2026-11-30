"""Partner-facing sentences. Short, dated, and labeled."""

from __future__ import annotations

from calder_abm.config_loader import display_stage, load_all
from calder_abm.util import long_date, money

COPY = {
    "not_forecast": "These are counts of companies, not a forecast.",
    "notes_caveat": (
        "The notes reader only catches phrases it was given. "
        "A known phrase becomes a recorded fact. "
        "The same phrase next to a doubt word does not answer the question. "
        "A fact written in other words is missed on purpose. "
        "Reading those paraphrases is a later phase."
    ),
    "association": "These figures are associations. They do not show that a program caused a sale.",
    "credit_rules": "The five credit rules are conventions, not measurements.",
    "stage_guide": (
        "This is a label from the October 8, 2026 meeting. "
        "It is not a chance of winning and it is not percent complete."
    ),
    "priority_score": (
        "These attention points add up written rules. They say who to look at first. "
        "They are not a probability and they are not a forecast."
    ),
    "icp_keep": "A company outside this profile stays on the list. A valuable pursuit can sit outside the target market.",
    "goal": (
        "The practice launched on November 12, 2024. "
        "The goal is 12 signed engagements by May 12, 2026, at about $340,000 each, "
        "from a $1.2 million marketing budget. Sales cycles are about 11 months. "
        "The figures on this page are what has happened. They are not a forecast."
    ),
    "how_built": (
        "Every line is marked Known, Inferred, or Unknown. "
        "Known means it is on a record. Inferred means a rule reached a conclusion. "
        "Unknown means the question is still open."
    ),
    "measures_not_cause": (
        "These are counts of what the records show. "
        "A ratio is one recorded figure divided by another. "
        "It does not show that a campaign caused a lead or a sale."
    ),
    "measures_illustration": (
        "James's conference example is an illustration of the arithmetic: "
        "$100,000 of spend, a $2,000 cost per lead, and 50 leads. "
        "It is not a target for this book, and it is not a result from these records."
    ),
    "measures_windows": (
        "The 30-day and 330-day lines count companies that first reached a stage in that window. "
        "The budget on file is not split by month, so those windows have no cost."
    ),
    "measures_unweighted": (
        "Pipeline value adds recorded fees. Stage percentages are not applied. This is not a forecast."
    ),
}


def stage_label(stage: str | None) -> str:
    return display_stage(load_all(), stage)


def relationship_label(value: str | None) -> str:
    labels = {
        "current": "Current client",
        "former": "Former client",
        "new": "New",
        "unknown": "Unknown",
        "off_list": "Not on the original target list",
    }
    return labels.get(value or "", value or "Unknown")


def tier_label(tier: str | None, on_list: bool = True) -> str:
    if not on_list:
        return "Not on the original target list"
    return tier or ""


def stage_guide_number(stage: str | None) -> int | None:
    """James's meeting label for a stage. Missing stages have no number."""
    weights = load_all()["stages"].get("reference_weights_not_a_forecast", {}).get("weights") or {}
    if stage not in weights:
        return None
    return int(weights[stage])


def stage_guide_line(stage: str | None) -> str:
    number = stage_guide_number(stage)
    if number is None:
        return "Stage guide: no number for this stage."
    return f"Stage guide: {number} ({stage_label(stage)})."


def known_sentence(template: str, when: str | None, extra: dict | None = None) -> str:
    data = {"date": long_date(when), "crm_stage": ""}
    if extra:
        data.update(extra)
    data["crm_stage"] = data.get("crm_stage") or "a later stage"
    try:
        body = template.format(**data)
    except (KeyError, IndexError):
        body = template
    return f"Known. {body}"


def inferred_sentence(rule_id: str, text: str) -> str:
    return f"Inferred ({rule_id}). {text}"


def unknown_sentence(rule_id: str, question: str) -> str:
    return f"Unknown ({rule_id}). {question}"


def ai_read_sentence(when: str | None, quote: str, label: str) -> str:
    return f"Inferred (AI-READ). The note on {long_date(when)} says “{quote}”. Read by AI as: {label}."


def fee_text(amount) -> str:
    rendered = money(amount)
    return rendered or "an unrecorded fee"


def review_label(iso: str) -> str:
    """Month count from the November 12, 2024 launch, for the four review dates."""
    months = {
        "2025-05-12": 6,
        "2025-11-11": 12,
        "2026-05-12": 18,
        "2026-11-11": 24,
    }
    pretty = long_date(iso)
    if iso in months:
        return f"{pretty} (month {months[iso]})"
    return pretty
