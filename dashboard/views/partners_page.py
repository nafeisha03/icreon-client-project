"""For the partners, as plain data for the React page. The counts and sentences are dashboard/partners.py's own
(build, touched, change_words, money, markdown), as on the Streamlit page; this only lays them out, in the words of
app.py's _partners. Nothing is worked out here and no model is called (AGENTS.md rule 27)."""

from __future__ import annotations

from calder_abm.text import stage_label
from dashboard import access, partners, ui
from dashboard.views.words import short_date

FOOT = "These are counts of what has happened, read from the records on file. Nothing on this page is worked out here; each number is the one its own page shows."


def _line(item: dict) -> dict:
    return {"id": item["account_id"], "name": item["name"], "text": item["text"]}


def _lines(items: list[dict]) -> dict:
    """The first lines of a group on the page, the rest folded under "N more"."""
    shown = items[: partners.LINES_SHOWN]
    rest = items[partners.LINES_SHOWN :]
    return {"shown": [_line(item) for item in shown], "more": [_line(item) for item in rest], "more_label": f"{len(rest)} more" if rest else ""}


def page(conn, dates: list[str], review: str, user: dict, info: dict, period: str) -> dict:
    keys = [item["key"] for item in partners.PERIODS]
    built = partners.build(conn, dates, review, user, info, period if period in keys else partners.DEFAULT_PERIOD)
    chosen = built["period"]
    out: dict = {
        "title": partners.PAGE,
        "review": review,
        "dates": [{"review": day, "short": short_date(day, dates[-1]), "words": ui.long_date(day)} for day in dates],
        "period": chosen["key"],
        "periods": [{"key": item["key"], "label": item["label"]} for item in partners.PERIODS],
    }
    if not built["companies"]:
        return out | {"empty": "No companies on this review date." if built["whole"] else "No company on the list names you as its owner on this date."}
    words = chosen["words"]
    counted = [row for row in built["stages"] if row["n"]]
    out |= {
        "head": {"label": f"As of {ui.long_date(review)} · {built['whose']}", "headline": built["headline"], "more": built["more"], "aside": built["aside"]},
        "moved": built["moved_date"],
        "period_note": chosen["note"],
        "stages_title": "Where the companies stand",
        "stages_head": ["Stage", "Companies", "Change"],
        "change_help": f"Companies at this stage now, less the companies at it at the start of the period. {chosen['note']}",
        "stages": [{"stage": row["stage"], "label": row["label"], "n": row["n"], "change": partners.change_words(row["change"])} for row in built["stages"]],
        "stage_press": "Press a stage to see its companies",
        "stage_boxes": [
            {
                "stage": row["stage"],
                "button": f"{stage_label(row['stage'])} · {row['n']}",
                "title": f"{row['label']}: {len(built['at_stage'][row['stage']])} {'company' if len(built['at_stage'][row['stage']]) == 1 else 'companies'}",
                "items": [{"id": item["account_id"], "name": item["name"], "text": f"is at {item['label']}. Next step: {item['step']}"} for item in built["at_stage"][row["stage"]]],
            }
            for row in counted
        ],
        "signed": {"title": f"Signed {words}", "empty": f"No company signed {words}." if not built["signed_in"] else "", **_lines(built["signed_in"])},
        "changed_title": f"What else changed {words}",
        "changed": [
            {"title": "Moved forward", "empty": "No other company moved forward." if not built["forward"] else "", **_lines(built["forward"])},
            {"title": "Went quiet, moved back or closed", "empty": "No company went quiet, moved back or closed." if not built["other"] else "", **_lines(built["other"])},
        ],
        "programs": None,
        "spend": None,
        "unknown_title": "What we still do not know",
        "unknown": built["unknown"] or ["Nothing is waiting on this date."],
        "download": "Download this page",
        "download_help": "One sheet with the same words and numbers, to take to the meeting. It opens in any text editor.",
        "foot": FOOT,
        "none_of_yours": "None of your companies.",
    }
    if built.get("spend"):
        shared = built["spend"]
        out["spend"] = {
            "title": shared["title"],
            "tag": shared["tag"],
            "line": shared["line"],
            "head": shared["head"],
            "rows": [{"id": line["account_id"], "name": line["name"], "label": line["label"], "programs": line["programs"], "share": line["share"]} for line in shared["rows"]],
            "notes": shared["notes"],
        }
    if built["programs"]:
        out["programs"] = {
            "title": built["programs_title"],
            "head": ["Program", "Budget", "Companies it touched", "Of those, moved forward", "Verdict"],
            "rows": [
                {"id": program["program_id"], "name": program["name"], "budget": partners.money(program["budget"]), "touched": program["touched"], "moved": program["moved"], "verdict": program["verdict"]}
                for program in built["programs"]
            ],
            "note": built["association"] + (" The evidence behind each verdict is on the Marketing page." if "Marketing" in access.pages(user) else ""),
            "press": "Press a program to see the companies it touched",
        }
    return out


def program(conn, review: str, user: dict, program_id: str, info: dict, dates: list[str]) -> dict | None:
    """The companies one program touched since the launch: an account leader gets the names of their own companies
    and the count of the others."""
    built = partners.build(conn, dates, review, user, info, partners.DEFAULT_PERIOD)
    found_program = next((item for item in built["programs"] if item["program_id"] == program_id), None)
    if found_program is None:
        return None
    found = partners.touched(conn, review, user, program_id)
    total = found["total"]
    said = f"{found_program['name']} touched {total} {'company' if total == 1 else 'companies'} since the launch. A touch is a recorded signal for this program; it is not a sale."
    if found_program["touched"] is not None and found_program["touched"] != total:
        said += f" The table counts {found_program['touched']}: the companies it touched before they moved forward."
    if not built["whole"]:
        mine = len(found["mine"])
        said += f" {mine} of them {'is' if mine == 1 else 'are'} yours."
    return {
        "title": found_program["name"],
        "said": said,
        "items": [
            {"id": item["account_id"], "name": item["name"], "text": f"is at {item['label']}. First touch {ui.long_date(item['first'])}, last touch {ui.long_date(item['last'])}."}
            for item in found["mine"]
        ],
    }


def sheet(conn, dates: list[str], review: str, user: dict, info: dict, period: str) -> tuple[str, str]:
    """The page as one sheet of Markdown, and its file name: the same words and numbers."""
    keys = [item["key"] for item in partners.PERIODS]
    built = partners.build(conn, dates, review, user, info, period if period in keys else partners.DEFAULT_PERIOD)
    return partners.markdown(built), partners.file_name(built)
