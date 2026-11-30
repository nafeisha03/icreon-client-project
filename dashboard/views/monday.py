"""Today as plain data: one person's companies in the order to work on them, grouped by what each needs this
week, what changed since the review date before, and what can wait.

The Streamlit page (app.py, _monday) is drawn from sort_out(), tiles(), moved_text(), cooling_line() and hold();
the React page gets page() as JSON from the service (server/). So the two show the same companies in the same
groups and order, in the same words (tests/test_views_monday.py holds them side by side).

Nothing is decided here that the rules did not write: the groups are the rules' attention labels, the order inside
a group is the rules' attention points and then the name, and every sentence repeats a rule's own words (AGENTS.md
rule 13). Read-only: this module never writes.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from calder_abm.config_loader import load_all
from calder_abm.text import stage_label
from dashboard import access, ui
from dashboard.queries import (
    account_tones,
    day_by_day,
    new_records,
    pipeline_rows,
    reviews,
)
from dashboard.views.words import (
    FILE_WORD_ONE,
    FILE_WORDS,
    RECORD_WORDS,
    a_or_an,
    long_dates,
    name_list,
    plural,
    short_date,
)

NEEDS_YOU = ("Act now", "Push", "Find out")
OPEN_STAGES = {"Qualified Lead", "Active Conversation", "Proposal / RFP", "Verbal Commitment", "Stalled"}
KINDS = ("act", "push", "find", "last_call", "rest")
NEEDED = ("act", "push", "find", "last_call")
GREY = "#6b7482"
NONE_OF_YOURS = "No company on the list names you as its owner on this date."
NONE_AT_ALL = "No companies on this review date."


def words() -> dict:
    """The one-word headings, the line under each and each one's colour, from config/today.yaml and the playbook:
    for Act, Push and Verify the line is the playbook's own sentence for that attention label."""
    cfg = load_all()
    conf = cfg["today"].get("my_monday") or {}
    said = {item["label"]: item["text"] for item in cfg["action_playbook"]["attention_order"]}
    colours = {key: value if re.fullmatch(r"#[0-9a-fA-F]{6}", str(value or "")) else GREY for key, value in (conf.get("colours") or {}).items()}
    return {
        "headings": dict(conf["headings"]),
        "lines": {"act": said["Act now"], "push": said["Push"], "find": said["Find out"], "last_call": conf["last_call_line"]},
        "colours": {key: colours.get(key, GREY) for key in conf["headings"]},
    }


def by_points(rows: list[dict]) -> list[dict]:
    """Most attention points first, then by name: the rules' own order."""
    return sorted(rows, key=lambda row: (-(row["priority_score"] or 0), row["account_name"]))


@dataclass
class Sorted:
    """One person's companies on one review date, sorted out the way Today shows them."""

    rows: list[dict]  # every company of theirs, in the list's own order
    groups: dict[str, list[dict]]  # act, push, find, last_call: most points first; rest: in the list's own order
    before: str | None  # the review date before this one, if there is one
    moved: list[tuple[dict, dict]]  # (now, then) for each company whose stage is different now: most points first
    fresh: list[dict]  # companies of theirs that were not on the list on the date before

    @property
    def needed(self) -> list[dict]:
        return [row for key in NEEDED for row in self.groups[key]]


def sort_out(conn, dates: list[str], review: str, user: dict) -> Sorted:
    """Which of the person's companies need them this week, under which heading, and what changed."""
    rows = access.visible(user, pipeline_rows(conn, review))
    groups = {
        "act": by_points([row for row in rows if row["attention"] == "Act now"]),
        "push": by_points([row for row in rows if row["attention"] == "Push"]),
        "find": by_points([row for row in rows if row["attention"] == "Find out"]),
        "last_call": by_points([row for row in rows if row["stage"] == "Stalled" and row["attention"] not in NEEDS_YOU]),
    }
    needed_ids = {row["account_id"] for key in NEEDED for row in groups[key]}
    groups["rest"] = [row for row in rows if row["account_id"] not in needed_ids]
    earlier = [day for day in dates if day < review]
    before = earlier[-1] if earlier else None
    then = {row["account_id"]: row for row in pipeline_rows(conn, before)} if before else {}
    moved = [(row, then[row["account_id"]]) for row in rows if row["account_id"] in then and then[row["account_id"]]["stage"] != row["stage"]]
    moved.sort(key=lambda pair: (-(pair[0]["priority_score"] or 0), pair[0]["account_name"]))
    fresh = [row for row in rows if before and row["account_id"] not in then]
    return Sorted(rows=rows, groups=groups, before=before, moved=moved, fresh=fresh)


def both_line(pursuits: int, both: int) -> str:
    """How many of the open pursuits also need the person this week: a count of the two tiles' companies."""
    if not pursuits:
        return ""
    if pursuits == 1:
        return "It needs you this week." if both else "It does not need you this week."
    if both == pursuits:
        return f"All {pursuits} need you this week."
    if not both:
        return "None of them needs you this week."
    return f"{both} of them {'needs' if both == 1 else 'need'} you this week."


def tiles(found: Sorted, said: dict | None = None) -> list[dict]:
    """The four counts at the top: label, number, and the line under the number. The first two count different
    things and each shows what it is made of: what the person does this week (the headings' words, in their colours)
    and where the open pursuits stand (their stages), with how many of those need the person this week."""
    said = said or words()
    head, colour = said["headings"], said["colours"]
    rows, before = found.rows, found.before
    needed = {row["account_id"] for row in found.needed}
    pursuits = [row for row in rows if row["stage"] in OPEN_STAGES]
    stages = Counter(row["stage"] for row in pursuits)
    return [
        {
            "label": "Need you this week",
            "value": len(found.needed),
            "line": f"of your {len(rows)} companies",
            "parts": [{"text": f"{len(found.groups[key])} to {head[key].lower()}", "colour": colour[key]} for key in NEEDED if found.groups[key]],
        },
        {
            "label": "Open pursuits",
            "value": len(pursuits),
            "line": "Qualified to Verbal win, and Stalled",
            "stages": [{"text": stage_label(stage), "n": stages[stage], "dot": ui.STAGE_COLORS[stage]} for stage in ui.STAGE_ORDER if stages.get(stage)],
            "both": both_line(len(pursuits), sum(1 for row in pursuits if row["account_id"] in needed)),
        },
        {
            "label": f"Changed since {ui.long_date(before)}" if before else "Changed",
            "value": len(found.moved) if before else "–",
            "line": "Stage is different now" if before else "This is the first review date",
        },
        {"label": "Signed", "value": sum(1 for row in rows if row["stage"] == "Signed Agreement"), "line": "Nothing to chase"},
    ]


def moved_text(row: dict, old: dict) -> str:
    """What the page says about a company whose stage is different now, after the company's name."""
    if row["stage"] == "Stalled":
        return f"went quiet: it was {old['label']} and is now Stalled."
    if row["stage"] == "Lost":
        return f"was lost. It was {old['label']}."
    if row["stage"] == "Signed Agreement":
        return f"signed. It was {old['label']}."
    return f"moved from {old['label']} to {row['label']}."


def cooling_line(conn, review: str, rows: list[dict]) -> str:
    """The one line about tone under what changed: a reading of the words, never evidence (AGENTS.md rule 14)."""
    tones = account_tones(conn, review)
    cooling = [row["account_name"] for row in rows if (tones.get(row["account_id"]) or {}).get("direction") == "Cooling"]
    return f"The tone of recent messages is cooling at {name_list(cooling)}. That is a reading of the words, not evidence." if cooling else ""


def hold(rows: list[dict]) -> list[dict]:
    """The companies that need nothing this week, under the step the rules chose for each: the steps in the order
    of their companies' attention points, and the companies in that order too."""
    steps: dict[str, list[dict]] = {}
    for row in by_points(rows):
        steps.setdefault(row["title"] or "No step chosen", []).append({"id": row["account_id"], "name": row["account_name"]})
    return [{"step": step, "companies": companies} for step, companies in steps.items()]


def hold_summary(heading: str, count: int) -> str:
    return f"{heading}: {count} {'company needs' if count == 1 else 'companies need'} nothing this week"


DAYS_TITLE = "What changed, day by day"


def day_line(item: dict) -> dict:
    """One record on the day-by-day card: the company, what the rules read in it, when it is dated if that is not the
    day it arrived, and the row it came from, as it is in the file."""
    said = " ".join(dict.fromkeys(long_dates(text) for text in item["said"]))
    if not said:
        said = RECORD_WORDS.get(item["kind"]) or f"{a_or_an(FILE_WORD_ONE.get(item['kind'], 'record')).capitalize()} is on file."
        if item["person"]:
            said = said.rstrip(".") + f", from {item['person']}{', ' + item['role'] if item['role'] else ''}."
    when = f" It is dated {ui.long_date(item['happened'])}." if item["happened"] != item["arrived"] and ui.long_date(item["happened"]) not in said else ""
    row = f", row {item['row']}" if item["row"] else ""
    ref = f" ({item['reference']})" if item["reference"] else ""
    return {
        "id": item["account_id"],
        "company": item["account_name"],
        "said": said + when,
        "source": f"{item['file']}{row}{ref}",
        "fields": [[str(name), str(value)] for name, value in item["fields"].items()],
    }


WHERE_LEAD = "Where this comes from."

def days(conn, rows: list[dict], review: str) -> dict:
    """What changed, day by day: the records that arrived about these companies, newest day first, each in the
    sentence the rules already wrote for it. Ordered by the day and then the company's name, never by importance
    (AGENTS.md rule 25). Nothing is judged and no model is called."""
    conf = load_all()["today"].get("day_by_day") or {}
    look_back = int(conf.get("look_back_days") or 30)
    cap = int(conf.get("max_lines_per_day") or 12)
    found = day_by_day(conn, [row["account_id"] for row in rows], review, look_back, int(conf.get("days_shown") or 7))
    if not found:
        return {"title": DAYS_TITLE, "note": "", "empty": f"No record about your companies arrived in the {look_back} days before {ui.long_date(review)}.", "days": []}
    out = []
    for index, day in enumerate(found):
        records = day["records"]
        companies = len({item["account_id"] for item in records})
        more = len(records) - cap
        out.append(
            {
                "day": day["day"],
                "head": f"{'Today, ' if day['day'] == review else ''}{ui.long_date(day['day'])}",
                "count": f"{plural(len(records), 'record', 'records')} about {plural(companies, 'company', 'companies')}",
                "open": index == 0,
                "records": [day_line(item) for item in records[:cap]],
                "more": f"And {more} more {'record' if more == 1 else 'records'} that day." if more > 0 else "",
            }
        )
    return {
        "title": DAYS_TITLE,
        "note": f"The last {plural(len(out), 'day', 'days')} with records about your companies, as of {ui.long_date(review)}. "
        "A record is listed on the day it arrived. Open a line to see the row as it is in the file.",
        "empty": "",
        "days": out,
        # the React page shows the newest day and folds the days before it under these words
        "earlier": plural(len(out) - 1, "earlier day", "earlier days") if len(out) > 1 else "",
    }


def where(conn, rows: list[dict], before: str | None, review: str) -> str:
    """Where this comes from: how many new records about the person's companies the tool read since the review date
    before, by kind, and the newest one's date."""
    arrived = new_records(conn, [row["account_id"] for row in rows], before, review)
    total = sum(item["n"] for item in arrived)
    if not total:
        return ""
    kinds = ", ".join(f"{item['n']} {(FILE_WORD_ONE if item['n'] == 1 else FILE_WORDS).get(item['source_file'], item['source_file'])}" for item in arrived)
    newest = max(item["newest"] for item in arrived)
    since = f"Since {ui.long_date(before)} the" if before else "The"
    return (
        f"{WHERE_LEAD} {since} tool read {total} new {'record' if total == 1 else 'records'} about your companies: {kinds}. "
        f"The newest is dated {ui.long_date(newest)}. A record counts only once it had happened and had arrived by the review date."
    )


def company(row: dict, kind: str, colour: str) -> dict:
    """One company as the cards and the panel show it, in the words the rules wrote."""
    chips = [{"text": row["label"], "dot": ui.STAGE_COLORS.get(row["stage"], "#aab2bd")}]
    if row["trend"]:
        chips.append({"text": row["trend"]})
    if row["confidence"]:
        chips.append({"text": f"{row['confidence']} confidence"})
    if row["attention"]:
        chips.append({"text": row["attention"], "colour": colour})
    return {
        "id": row["account_id"],
        "name": row["account_name"],
        "kind": kind,
        "line": f"{row['account_name']} · {row['label']} · {row['confidence']} confidence",
        "stage": row["label"],
        "chips": chips,
        "step": row["title"] or "No action was chosen.",
        "who": row["who"] or "Not named",
        "channel": row["channel"] if row["channel"] and row["channel"] != "None" else "",
        "why": row["reason"] or "",
    }


def week(conn, dates: list[str], review: str, user: dict, said: dict | None = None) -> dict:
    """One review date of Today for one person, as the page shows it, top to bottom."""
    said = said or words()
    head, colour, lines = said["headings"], said["colours"], said["lines"]
    demo_last = str(load_all()["scenario"]["review_dates"][-1])
    # a date before the demonstration's last one is folded behind "Earlier" in the week picker
    out = {"review": review, "short": short_date(review, dates[-1]), "review_words": ui.long_date(review), "older": review < demo_last}
    found = sort_out(conn, dates, review, user)
    if not found.rows:
        return out | {"empty": NONE_AT_ALL if access.scope(user) == "all" else NONE_OF_YOURS}
    rows, groups, before = found.rows, found.groups, found.before
    needed = found.needed
    out["sentence"] = f"Your briefing as of {ui.long_date(review)}. {len(rows)} companies are yours. {len(needed)} need you this week."
    out["strip"] = {
        "label": f"{len(rows)} companies: " + ", ".join(f"{len(groups[key])} {head[key].lower()}" for key in KINDS if groups[key]),
        "groups": [{"kind": key, "word": f"{len(groups[key])} to {head[key].lower()}", "ids": [row["account_id"] for row in groups[key]]} for key in KINDS if groups[key]],
    }
    out["tiles"] = tiles(found, said)
    sections, number = [], 0
    for key in NEEDED:
        if groups[key]:
            number += 1
            sections.append({"kind": key, "number": number, "heading": head[key], "count": len(groups[key]), "line": lines[key], "ids": [row["account_id"] for row in groups[key]]})
    out["sections"] = sections
    out["calm"] = "" if needed else "Nothing needs you this week."
    out["changed"] = None
    if before:
        items = [{"id": row["account_id"], "name": row["account_name"], "text": moved_text(row, old)} for row, old in found.moved]
        items += [{"id": row["account_id"], "name": row["account_name"], "text": "is new on your list."} for row in found.fresh]
        cooling = cooling_line(conn, review, rows)
        out["changed"] = {
            "number": number + 1,
            "heading": head["changed"],
            "count": len(found.moved) + len(found.fresh),
            "line": f"Since {ui.long_date(before)}: the companies whose stage is different now.",
            "items": items,
            "cooling": cooling,
            "empty": "" if items or cooling else "No company of yours changed stage.",
        }
    rest = groups["rest"]
    out["hold"] = {"summary": hold_summary(head["rest"], len(rest)), "groups": hold(rest)} if rest else None
    out["companies"] = [company(row, key, colour[key]) for key in KINDS for row in groups[key]]
    out["days"] = days(conn, rows, review)
    out["where"] = where(conn, rows, before, review)
    # the same lines, folded on the React page: where the records came from, and the reading of tone (never evidence)
    cooling = (out["changed"] or {}).get("cooling") or ""
    lines = [line for line in (out["where"][len(WHERE_LEAD) :].strip() if out["where"].startswith(WHERE_LEAD) else out["where"], cooling) if line]
    out["proof"] = {"title": WHERE_LEAD.rstrip("."), "lines": lines} if lines else None
    return out


def page(conn, user: dict) -> dict:
    """Today for one person on every review date on the list, oldest first, with the words and colours it uses."""
    dates = reviews(conn)
    said = words()
    first = (user.get("name") or "").split(" ")[0]
    return {
        "greeting": f"Good morning, {first}.",
        "headings": said["headings"],
        "colours": said["colours"],
        "labels": {"next": "Next step", "path": "On each review date", "before": "The review date before", "after": "The review date after", "close": "Close", "earlier": "Earlier"},
        "weeks": [week(conn, dates, review, user, said) for review in dates],
    }
