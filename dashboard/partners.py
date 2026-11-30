"""For the partners: one page that answers "is it working?" in plain words, with counts only.

Nothing is decided here and nothing new is worked out. Every number is read from what the pipeline stored
and is the same number another page shows: Pipeline (the stage of each company), Marketing (the programs
and their verdicts) and Data health. There is no forecast on this page, no rule code, no model and no cost.

Management sees every company. An account leader sees the same page for their own companies; when their
role says so (practice_totals in config/roles.yaml) the page also carries the whole practice's totals, so
one person can answer the question: the signed count against the goal, and the marketing programs. Those
are counts and name no company of another leader. Nobody else sees the page.
"""

from __future__ import annotations

import calendar
from collections import Counter
from datetime import date
from operator import itemgetter

from calder_abm.config_loader import load_all
from calder_abm.text import COPY, stage_label
from dashboard import access, book, spend, ui
from dashboard.queries import (
    marketing,
    marketing_measures,
    pipeline_rows,
    program_progress,
    program_touches,
    quality,
    stage_history,
    stages_between,
)

PAGE = "For the partners"

# The pursuit from its start to a signature, and the two places a company can leave it.
ACTIVE = [stage for stage in ui.STAGE_ORDER if stage not in ("Stalled", "Lost")]
# The order a partner reads: signed first, then down the pursuit, then the companies that left it.
ORDER = [*reversed(ACTIVE), "Stalled", "Lost"]
# How many lines of "what moved" are shown before the rest is folded away.
LINES_SHOWN = 6
# How the two program counts are counted, said under the table. They are the counts in each program's sentence on Marketing.
COUNTED = "A company is counted for a program when the program touched it before the company moved forward."


def stage_words(stage: str) -> str:
    """A stage in a partner's words, with the tool's own word in brackets where the two differ."""
    label = stage_label(stage)
    if stage == "Verbal Commitment":
        return f"Said yes, not yet signed ({label})"
    if stage == "Stalled":
        return f"Went quiet ({label})"
    return label


# The periods a partner can choose. They move with the review date; no date is written in a heading.
PERIODS = [
    {"key": "6", "label": "Last 6 months", "months": 6, "words": "in the last 6 months"},
    {"key": "12", "label": "Last 12 months", "months": 12, "words": "in the last 12 months"},
    {"key": "launch", "label": "Since launch", "months": None, "words": "since the launch"},
]
DEFAULT_PERIOD = "6"


def _months_back(iso: str, months: int) -> str:
    day = date.fromisoformat(iso[:10])
    total = day.year * 12 + (day.month - 1) - months
    year, month = divmod(total, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1])).isoformat()


def period_start(dates: list[str], review: str, key: str) -> dict:
    """Where a period starts, for this review date: {"key", "label", "words", "kind", "date", "note"}.
    kind "review": the review date on the list closest to that many months back, so the counts are the ones
    that date's own pages show. kind "launch": the day the practice launched, when the period reaches back
    to it or past it (and always for "Since launch"). The note says in words which day was used."""
    period = next((item for item in PERIODS if item["key"] == key), None) or next(item for item in PERIODS if item["key"] == DEFAULT_PERIOD)
    launch = load_all()["scenario"]["launch_date"]
    out = {"key": period["key"], "label": period["label"], "words": period["words"]}
    earlier = [day for day in dates if day < review]
    if period["months"] is None:
        return {**out, "kind": "launch", "date": launch, "note": f"Counted from the launch of the practice on {ui.long_date(launch)}."}
    target = _months_back(review, period["months"])
    if target <= launch or not earlier:
        return {
            **out,
            "kind": "launch",
            "date": launch,
            "note": f"The practice launched on {ui.long_date(launch)}, less than {period['months']} months before this date, so the period starts at the launch.",
        }
    start = min(earlier, key=lambda day: (abs(date.fromisoformat(day).toordinal() - date.fromisoformat(target).toordinal()), day))
    return {
        **out,
        "kind": "review",
        "date": start,
        "note": f"Counted from {ui.long_date(start)}, the review date closest to {period['months']} months before {ui.long_date(review)}.",
    }


def _day(iso: str, review: str) -> str:
    """A date in words, without the year when it is the review date's year."""
    day = date.fromisoformat(iso[:10])
    return f"{day.strftime('%B')} {day.day}" if iso[:4] == review[:4] else ui.long_date(iso)


def _when(conn, account_id: str, stage: str, before: str, review: str, between: dict[str, dict[str, str]]) -> str:
    """When a company came to the stage it is at: "on <day>" when a record inside the period dates it, else
    "by <day>", the first review date on the list that shows it there. Going quiet is never dated by a
    record (it is time passing), so it is always the review date that first showed it."""
    history = stage_history(conn, account_id, review)
    if stage != "Stalled" and history and history[-1]["stage"] == stage and before < history[-1]["occurred_at"][:10] <= review:
        return f"on {_day(history[-1]['occurred_at'], review)}"
    first = review
    for day in sorted(between, reverse=True):
        if between[day].get(account_id) != stage:
            break
        first = day
    return f"by {_day(first, review)}"


def _moves(conn, rows: list[dict], then: dict[str, dict], before: str, review: str, from_launch: bool = False) -> tuple[list[dict], list[dict]]:
    """The companies whose stage is different now, as sentences: (moved forward, went quiet or back or closed).
    Counted from the launch, every company started as a target, so a sentence says where it is and since when."""
    between = stages_between(conn, before, review)
    forward, other = [], []
    for row in rows:
        old = then.get(row["account_id"])
        if old is not None and old["stage"] == row["stage"]:
            continue
        name, now = row["account_name"], row["label"]
        when = _when(conn, row["account_id"], row["stage"], before, review, between)
        if old is None:
            # not on the list when the period started: it came onto the list inside the period
            item = {"account_id": row["account_id"], "name": name, "from": "", "to": row["stage"], "when": when}
            came = "It was not on the target list at the launch." if from_launch else "It was not on the list at the start of the period."
            if row["stage"] == "Stalled":
                other.append({**item, "text": f"went quiet ({now}) {when}. {came}"})
            elif row["stage"] == "Lost":
                other.append({**item, "text": f"was closed as lost {when}. {came}"})
            elif row["stage"] == "Signed Agreement":
                forward.append({**item, "text": f"signed {when}. {came}"})
            else:
                forward.append({**item, "text": f"is new on the list, at {now} {when}."})
            continue
        was = old["label"]
        item = {"account_id": row["account_id"], "name": name, "from": old["stage"], "to": row["stage"], "when": when}
        if from_launch:
            if row["stage"] == "Stalled":
                other.append({**item, "text": f"went quiet ({now}) {when}."})
            elif row["stage"] == "Lost":
                other.append({**item, "text": f"was closed as lost {when}."})
            elif row["stage"] == "Signed Agreement":
                forward.append({**item, "text": f"signed {when}."})
            else:
                forward.append({**item, "text": f"reached {now} {when}."})
        elif row["stage"] == "Stalled":
            other.append({**item, "text": f"went quiet ({now}) {when}. It was at {was}."})
        elif row["stage"] == "Lost":
            other.append({**item, "text": f"was closed as lost {when}. It was at {was}."})
        elif old["stage"] == "Stalled":
            forward.append({**item, "text": f"came back {when}: it had gone quiet ({was}) and is at {now} again."})
        elif old["stage"] == "Lost":
            forward.append({**item, "text": f"came back {when}: it was closed as lost and is at {now} again."})
        elif ACTIVE.index(row["stage"]) < ACTIVE.index(old["stage"]):
            other.append({**item, "text": f"moved back from {was} to {now} {when}."})
        elif row["stage"] == "Signed Agreement":
            forward.append({**item, "text": f"signed {when}. It was at {was}."})
        else:
            forward.append({**item, "text": f"moved from {was} to {now} {when}."})

    # the order of the stage table above it (signed first), then the name: no order of this page's own
    return sorted(forward, key=lambda item: (ORDER.index(item["to"]), item["name"])), sorted(other, key=lambda item: (ORDER.index(item["to"]), item["name"]))


def _names(names: list[str], limit: int = 6) -> str:
    shown = names[:limit]
    more = len(names) - len(shown)
    if more > 0:
        return ", ".join(shown) + f", and {more} more"
    if len(shown) > 1:
        return ", ".join(shown[:-1]) + " and " + shown[-1]
    return shown[0] if shown else ""


def _is_are(n: int, one: str, many: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {many}"


def _programs(conn, review: str) -> list[dict]:
    """One row per program, largest budget first: the numbers the Marketing page already shows."""
    progress = program_progress(conn, review)
    recent = {
        row["scope"]: int(row["value_num"] or 0)
        for row in marketing_measures(conn, review)
        if row["measure_key"] == "companies_touched" and row["window_days"] == 330
    }
    out = []
    for program in sorted(marketing(conn, review), key=lambda p: (-(p["spend"] or 0), p["program_name"])):
        counted = progress.get(program["program_id"]) or {}
        out.append(
            {
                "program_id": program["program_id"],
                "name": program["program_name"],
                "budget": int(program["spend"] or 0),
                "touched": counted.get("touched"),
                "moved": counted.get("moved"),
                "recent": recent.get(program["program_id"]),
                "verdict": program["verdict"],
            }
        )
    return out


def _unknown(conn, rows: list[dict], whole: bool, programs: list[dict]) -> list[str]:
    """What is still not known, in words. Each line is a count another page shows; a count of zero is left out."""
    from calder_abm.intake import after_last_review

    yours = "" if whole else "of your "
    lines = []
    find = sorted(row["account_name"] for row in rows if row["attention"] == "Find out")
    if find:
        lines.append(
            f"{_is_are(len(find), f'{yours}company has', f'{yours}companies have')} a question to answer before more time is spent on "
            f"{'it' if len(find) == 1 else 'them'}: {_names(find)}."
        )
    thin = sorted(row["account_name"] for row in rows if row["confidence"] == "Low")
    if thin:
        lines.append(
            f"For {_is_are(len(thin), f'{yours}company', f'{yours}companies')} the records are too thin to be sure of the stage (low confidence): {_names(thin)}."
        )
    late = after_last_review(conn)
    mine = {row["account_name"] for row in rows}
    waiting = sum(n for name, n in late["companies"] if whole or name in mine)
    if waiting:
        lines.append(
            f"{_is_are(waiting, 'record is', 'records are')} dated after {ui.long_date(late['last'])}, the last review date. "
            f"{'It is' if waiting == 1 else 'They are'} stored and not counted yet, so a company can look quieter than it is."
        )
    unowned = sum(1 for row in rows if not row["owner"])
    if whole and unowned:
        lines.append(f"{_is_are(unowned, 'company names', 'companies name')} no account leader, so nobody is asked to follow {'it' if unowned == 1 else 'them'} up.")
    # the programs, when this person sees them
    unsure = [program["name"] for program in programs if program["verdict"] == "Insufficient evidence"]
    if unsure:
        lines.append(f"Too few companies to judge {_is_are(len(unsure), 'program', 'programs')}: {_names(unsure, 12)}.")
    silent = [program["name"] for program in programs if program["recent"] == 0]
    if silent:
        lines.append(f"{_is_are(len(silent), 'program', 'programs')} touched no company in the last 330 days: {_names(silent, 12)}.")
    notes = sum(row["n"] for row in quality(conn)[0]) if whole else 0
    if notes:
        lines.append(f"The files held {_is_are(notes, 'problem', 'problems')} that the tool wrote down and did not repair. They are listed on Data health.")
    return lines


def _at_launch(rows: list[dict]) -> dict[str, dict]:
    """Every company on the target list as it was on the day of the launch: a target, with nothing recorded yet.
    A company that is not on the target list was not on the list that day."""
    return {row["account_id"]: {"stage": "Target", "label": stage_label("Target")} for row in rows if row["on_target_list"]}


def build(conn, dates: list[str], review: str, user: dict, info: dict | None = None, period: str = DEFAULT_PERIOD) -> dict:
    """Everything the page says, for this person on this review date, counted over the chosen period
    (a key of PERIODS)."""
    whole = access.scope(user) == "all"
    practice = access.sees_practice(user)
    everyone = pipeline_rows(conn, review)
    rows = access.visible(user, everyone)
    start = period_start(dates, review, period)
    if start["kind"] == "launch":
        then = _at_launch(rows)
        # a record of the launch day itself counts as inside the period
        before = date.fromordinal(date.fromisoformat(start["date"]).toordinal() - 1).isoformat()
    else:
        then = {row["account_id"]: row for row in access.visible(user, pipeline_rows(conn, start["date"]))}
        before = start["date"]
    now_counts = Counter(row["stage"] for row in rows)
    then_counts = Counter(row["stage"] for row in then.values())
    stages = [
        {"stage": stage, "label": stage_words(stage), "n": now_counts.get(stage, 0), "change": now_counts.get(stage, 0) - then_counts.get(stage, 0)}
        for stage in ORDER
        if now_counts.get(stage) or then_counts.get(stage)
    ]
    # the companies behind each count, by name: the stage and the next step are the Pipeline page's own
    at_stage = {
        stage: [
            {"account_id": row["account_id"], "name": row["account_name"], "label": row["label"], "step": row["title"] or "No step was chosen.", "who": row["who"] or ""}
            for row in sorted(rows, key=itemgetter("account_name"))
            if row["stage"] == stage
        ]
        for stage in ORDER
        if now_counts.get(stage)
    }
    signed, verbal = now_counts.get("Signed Agreement", 0), now_counts.get("Verbal Commitment", 0)
    goal = load_all()["scenario"]["goal"]
    more = f"{_is_are(verbal, 'more has', 'more have')} said yes and {'is' if verbal == 1 else 'are'} not yet signed."
    the_goal = (
        f"{goal['signed_engagements']} signed engagements by {ui.long_date(goal['by_date'])}, "
        f"from a ${goal['budget'] / 1_000_000:g} million marketing budget."
    )
    if whole:
        whose = "Every company on the list"
        headline = f"{_is_are(signed, 'company is', 'companies are')} signed. The goal was {goal['signed_engagements']}."
        aside = f"The goal: {the_goal}"
    else:
        whose = f"{user['name']}'s {_is_are(len(rows), 'company', 'companies')}"
        headline = f"{signed} of your {_is_are(len(rows), 'company is', 'companies are')} signed."
        if practice:
            # the one count of the whole practice an account leader is given: the Overview's signed companies
            all_signed = sum(1 for row in everyone if row["stage"] == "Signed Agreement")
            aside = f"The whole practice: {_is_are(all_signed, 'company is', 'companies are')} signed. The goal was {the_goal}"
        else:
            aside = "These are your companies only. The whole practice, with the marketing programs, is on management's page."
    forward, other = _moves(conn, rows, then, before, review, from_launch=start["kind"] == "launch")
    signed_in = [item for item in forward if item["to"] == "Signed Agreement"]
    forward = [item for item in forward if item["to"] != "Signed Agreement"]
    fresh = sorted(row["account_name"] for row in rows if row["account_id"] not in then)
    programs = _programs(conn, review) if practice else []
    today = (info or {}).get("today") or {}
    return {
        "review": review,
        "period": start,
        "whole": whole,
        "whose": whose,
        "companies": len(rows),
        "signed": signed,
        "verbal": verbal,
        "headline": headline,
        "more": more,
        "aside": aside,
        "moved_date": book.moved_line(info or {}) if today.get("moved") and review > today.get("demo_last", review) else "",
        "stages": stages,
        "at_stage": at_stage,
        "signed_in": signed_in,
        "forward": forward,
        "other": other,
        "new": fresh,
        "programs": programs,
        # each of these companies' share of the programs' budgets: an estimate by a written rule (dashboard/spend.py)
        "spend": spend.for_companies(conn, review, rows) if practice else None,
        "programs_title": "What the marketing programs did" + ("" if whole else ", for the whole practice"),
        "association": (COPY["association"] + " " + COUNTED) if programs else "",
        "unknown": _unknown(conn, rows, whole, programs),
    }


def touched(conn, review: str, user: dict, program_id: str) -> dict:
    """The companies a program touched since the launch, as the Marketing page lists them: a recorded signal
    for the program that had happened and arrived by the review date. An account leader is given the names
    of their own companies only, and the count of the rest.
    {"total": n, "mine": [{"account_id", "name", "label", "first", "last", "touches"}], "others": n}"""
    names = {row["account_name"]: row for row in access.visible(user, pipeline_rows(conn, review))}
    found = program_touches(conn, program_id, review, None)
    mine = [
        {
            "account_id": names[item["account_name"]]["account_id"],
            "name": item["account_name"],
            "label": stage_label(item["stage"]) if item["stage"] else "",
            "first": item["first_touch"],
            "last": item["last_touch"],
            "touches": item["touches"],
        }
        for item in sorted(found, key=itemgetter("account_name"))
        if item["account_name"] in names
    ]
    return {"total": len(found), "mine": mine, "others": len(found) - len(mine)}


def change_words(change: int | None) -> str:
    if change is None:
        return ""
    return f"{change:+d}" if change else "0"


def money(amount: int) -> str:
    return f"${amount:,}"


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    """A Markdown table whose columns line up, so it also reads as plain text."""
    widths = [max(len(str(cell)) for cell in column) for column in zip(head, *rows, strict=True)]

    def line(cells: list[str]) -> str:
        return "| " + " | ".join(str(cell).ljust(width) for cell, width in zip(cells, widths, strict=True)) + " |"

    return [line(head), "| " + " | ".join("-" * width for width in widths) + " |", *[line(row) for row in rows]]


def markdown(page: dict) -> str:
    """The page as one sheet of Markdown for the meeting: the same words and the same numbers."""
    review, period = page["review"], page["period"]
    cfg = load_all()["scenario"]
    out = [
        f"# {cfg['firm_name']} · {cfg['practice_name']}: for the partners",
        "",
        f"As of {ui.long_date(review)}. {page['whose']}. {period['label']}.",
        "",
        f"**{page['headline']} {page['more']}**",
        "",
        page["aside"],
    ]
    if page["moved_date"]:
        out += ["", page["moved_date"]]
    out += ["", "## Where the companies stand", ""]
    out += _table(["Stage", "Companies", f"Change {period['words']}"], [[row["label"], row["n"], change_words(row["change"])] for row in page["stages"]])
    out += ["", period["note"]]
    out += ["", f"## Signed {period['words']}", ""]
    out += [f"- {item['name']} {item['text']}" for item in page["signed_in"]] or [f"- No company signed {period['words']}."]
    out += ["", f"## What else changed {period['words']}", "", "Moved forward:", ""]
    out += [f"- {item['name']} {item['text']}" for item in page["forward"]] or ["- No other company moved forward."]
    out += ["", "Went quiet, moved back or closed:", ""]
    out += [f"- {item['name']} {item['text']}" for item in page["other"]] or ["- No company went quiet, moved back or closed."]
    if page["programs"]:
        out += ["", f"## {page['programs_title']}", ""]
        out += _table(
            ["Program", "Budget", "Companies it touched", "Of those, moved forward", "Verdict"],
            [[p["name"], money(p["budget"]), _shown(p["touched"]), _shown(p["moved"]), p["verdict"]] for p in page["programs"]],
        )
        out += ["", page["association"]]
    if page.get("spend"):
        shared = page["spend"]
        out += ["", f"## {shared['title']} ({shared['tag'].lower()})", "", shared["line"], ""]
        out += _table(shared["head"], [[line["name"], line["label"], line["programs"], line["share"]] for line in shared["rows"]])
        out += ["", *shared["notes"]]
    out += ["", "## What we still do not know", ""]
    out += [f"- {line}" for line in page["unknown"]] or ["- Nothing is waiting on this date."]
    out += ["", "These are counts of what has happened, read from the records on file. Demonstration with synthetic data.", ""]
    return "\n".join(out)


def _shown(value) -> str:
    return "" if value is None else str(value)


def file_name(page: dict) -> str:
    who = "all-companies" if page["whole"] else page["whose"].split("'s ")[0].replace(" ", "-")
    return f"For-the-partners-{who}-{page['review']}.md"
