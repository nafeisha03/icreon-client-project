"""Background and proof, folded at the foot of a company's page: one tab at a time, nothing in it needed to act
(AGENTS.md rule 29). The words are the Streamlit page's (app.py, the PROOF tabs and the helpers _people, _tone_card,
_windows, _trace_html, _history, _facts and _team). Nothing here decides anything, and nothing calls a model.
"""

from __future__ import annotations

import re
from collections import Counter

from calder_abm.config_loader import load_all
from calder_abm.text import COPY, stage_label
from calder_abm.util import loads
from dashboard import book, ui
from dashboard.queries import (
    ai_draft,
    contacts,
    measurements,
    signals_for,
    stage_history,
    statements,
    tone_texts,
    trace,
)
from dashboard.views.words import name_list

TITLE = "Background and proof"
TABS = ["Time line", "People", "Tone", "Priority and profile", "How we got here", "Full history", "Facts", "For the team", "Marketing spend"]
NONE = "None for this date."


def facts(lines: list[str]) -> list[dict]:
    """Each line once, with how many times it is on the record when that is more than once."""
    counted = Counter(lines)
    return [{"text": text, "times": f"({counted[text]} times)" if counted[text] > 1 else ""} for text in dict.fromkeys(lines)]


def marked(body: str, positive: list[str], negative: list[str]) -> list[list[str]]:
    """A text as parts, each marked "pos" or "neg" where it is one of the words the tone counted, else "". The page
    draws the marked parts in bold; the text itself is never read as markup."""
    phrases = [(phrase, "neg") for phrase in {p[4:] if p.startswith("not ") else p for p in negative}]
    phrases += [(phrase, "pos") for phrase in {p[4:] if p.startswith("not ") else p for p in positive}]
    phrases = [item for item in phrases if item[0]]
    if not phrases:
        return [[body, ""]]
    kinds = {phrase.lower(): kind for phrase, kind in phrases}
    pattern = re.compile(r"(?i)(?<!\w)(" + "|".join(re.escape(phrase) for phrase, _kind in sorted(phrases, key=lambda item: -len(item[0]))) + r")(?!\w)")
    parts, at = [], 0
    for found in pattern.finditer(body):
        if found.start() > at:
            parts.append([body[at : found.start()], ""])
        parts.append([found.group(0), kinds.get(found.group(0).lower(), "")])
        at = found.end()
    if at < len(body):
        parts.append([body[at:], ""])
    return parts


def tone_line(text: dict, labels: dict) -> dict:
    who = labels.get(text["source"], text["source"])
    person = ", ".join(part for part in (text.get("person_name"), text.get("role")) if part)
    by = who + (f" ({person})" if person and text["source"] == "client_reply" else "")
    return {
        "when": f"{ui.long_date(text['occurred_at'])} · {by}",
        "tone": text["tone"],
        "probable": "probable match" if text.get("probable") else "",
        "parts": marked(text["body"] or "", list(text["positive"]), list(text["negative"])),
    }


def tone(conn, account_id: str, review: str, reading: dict | None) -> dict:
    rules = load_all()["tone"]
    if not reading or not reading["readings"]:
        return {"empty": "Too little text to read a tone."}
    texts = tone_texts(conn, account_id, review, int(rules["window_days"]))
    if reading["basis"] == "client":
        texts = [text for text in texts if text["source"] == "client_reply"] + [text for text in texts if text["source"] != "client_reply"]
    return {
        "title": "Tone of recent messages",
        "summary": reading["summary"],
        "lines": [tone_line(text, rules["labels"]) for text in texts[:3]],
        "caveat": rules["labels"]["caveat"],
        "all_title": f"All {len(texts)} texts read for the tone" if len(texts) > 3 else "",
        "all": [tone_line(text, rules["labels"]) for text in texts] if len(texts) > 3 else [],
    }


def people(conn, account_id: str, review: str) -> dict:
    found = contacts(conn, account_id, review)
    deciders = [person for person in found if person["decision_maker"]]
    others = [person for person in found if not person["decision_maker"]]

    def line(person) -> dict:
        tags = []
        if person["influential"] and not person["seen_by_marketing"]:
            tags.append("not seen by marketing")
        if person["stale"]:
            tags.append("stale contact")
        if person["left_date"]:
            tags.append(f"left {ui.long_date(person['left_date'])}")
        return {"name": person["person_name"], "role": person["role"] or "Role not recorded", "tags": ", ".join(tags)}

    if not found:
        return {"empty": "No named contacts."}
    return {
        "deciders_title": f"Decision makers ({len(deciders)})",
        "deciders": [line(person) for person in deciders],
        "deciders_empty": "" if deciders else "No decision maker is named on the record.",
        "others_title": f"Other people ({len(others)})" if others else "",
        "others": [line(person) for person in others],
    }


def time_line(conn, account_id: str, review: str, written: set[str]) -> dict:
    """The record in time order: each stage the rules gave the company on each review date, and the dated records."""
    stages = stage_history(conn, account_id, review)
    events = signals_for(conn, account_id, review)
    if not events and not stages:
        return {"title": "The record on a time line", "empty": "No dated record on or before this review date."}
    return {
        "title": "The record on a time line",
        "stages": [{"date": ui.long_date(item["occurred_at"]), "stage": stage_label(item["stage"])} for item in stages],
        "events": [
            {"date": ui.long_date(event["occurred_at"]), "summary": event["summary"], "note": "from a note written at the firm on this page" if event.get("record_id") in written else ""}
            for event in events
        ],
        "empty": "",
    }


def priority(conn, row: dict, review: str) -> dict:
    detail = loads(row.get("priority_json")) or {}
    comps = detail.get("components") or []
    top = max([abs(int(item.get("points") or 0)) for item in comps] + [1])
    measures = measurements(conn, row["account_id"], review)
    return {
        "title": "Why this priority",
        "score": str(row["priority_score"]) if row["priority_score"] is not None else "—",
        "band": f"attention points · {row['priority_band'] or 'Not scored'}",
        "components": [
            {"points": f"{'+' if int(item.get('points') or 0) > 0 else ''}{int(item.get('points') or 0)}", "text": item.get("text") or "", "minus": int(item.get("points") or 0) < 0, "share": round(abs(int(item.get("points") or 0)) / top * 100)}
            for item in comps
        ],
        "profile_title": f"Profile: {row['icp_fit'] or 'Profile not read'}",
        "activity_title": "Activity" if measures else "",
        "activity": [item["summary"] for item in measures],
        "details_title": "Profile details",
        "icp_text": ui.plain(detail["icp_text"]) if detail.get("icp_text") else "",
        "profile": [f"{'✓' if item.get('result') == 'met' else '–'} {item.get('text')}" for item in detail.get("profile") or []],
        "keep": COPY["icp_keep"],
    }


def how(conn, account_id: str, review: str, chain: dict, draft: dict) -> dict:
    """How we got here: the AI's explanation of the step when one passed the check, and each decision with the records
    behind it. A trace shows where a fact came from, not that it is true (AGENTS.md rule 12)."""
    out: dict = {"draft": None, "rejected": "", "title": "How we got here: each decision and the records behind it", "lede": "", "parts": [], "none": ""}
    if draft.get("status") == "draft":
        out["draft"] = {
            "title": "Why this step, in plain words",
            "label": draft.get("label") or "Draft: needs the account owner’s approval.",
            "summary": draft.get("summary") or "",
            "reasons": [item.get("text") or "" for item in draft.get("reasons") or []],
        }
    elif draft.get("status") == "rejected":
        out["rejected"] = f"An AI explanation was written but is not shown: it failed the fact check ({draft.get('problems')}). The playbook step above stands."
    if chain:
        out["lede"] = chain["lede"]
        for part in [chain["action"], chain["stage"], chain["trend"], *chain["confidence"]]:
            records, sources = [], []
            for record in part["records"]:
                tags = [tag for tag in (record.get("assertion") or "", "read by AI, needs review" if record["read_by_ai"] else "", "probable match" if record["probable"] else "") if tag]
                records.append({"when": ui.short_date(record["occurred_at"]), "label": record["label"], "quote": f"“{record['quote']}”" if record["quote"] else "", "basis": record["basis"], "tags": tags})
                ref = f", {record['reference']}" if record["reference"] else ""
                opp = ""
                if record.get("opportunity_id"):
                    opp = f" Opportunity: {record.get('opportunity') or chain.get('opportunity_missing') or ''} ({record['opportunity_id']})."
                sources.append(f"{ui.short_date(record['occurred_at'])}: {record['file']} row {record['row']}{ref}. Arrived {record['arrived']}. {record['method']}.{opp}")
            out["parts"].append(
                {
                    "title": f"{part['title']}: {part['value']}",
                    "rule": f"Rule: {part['rule_text']}" if part["rule_text"] else "",
                    "records": records,
                    "empty": part["no_record"] or "",
                    "more": f"{part['more']} earlier records also support this." if part["more"] else "",
                    "alone": part["not_independent"] or "",
                    "sources_title": "Where these records came from" if sources else "",
                    "sources": sources,
                }
            )
    elif draft.get("status") not in ("draft", "rejected"):
        out["none"] = "No decision is recorded for this date."
    return out


def history(conn, account_id: str, review: str, written: set[str]) -> dict:
    from calder_abm.opportunity_view import lines_for

    opps = lines_for(conn, account_id, review)
    events = signals_for(conn, account_id, review)
    return {
        "opps_title": "Opportunities",
        "opps": [f"{opp['name']} — {'$' + format(int(opp['fee']), ',') if opp['fee'] else 'fee not recorded'}. {opp['contract_type'] or ''}".strip() for opp in opps],
        "opps_empty": "" if opps else "No opportunity on the file.",
        "title": "Every record, newest first",
        "events": [
            {
                "date": ui.long_date(event["occurred_at"]),
                "summary": event["summary"],
                "tags": [tag for tag in ("probable match" if event["match_confidence"] == "probable" else "", "read by AI" if event.get("read_by") == "ai" else "", "from a note written at the firm on this page" if event.get("record_id") in written else "") if tag],
            }
            for event in reversed(events)
        ],
        "empty": "" if events else "Nothing on or before this review date.",
    }


def team(row: dict, chain: dict, draft: dict, said: list[dict]) -> dict:
    lines = [f"Next step: action {row.get('action_id') or 'none'}."]
    if chain:
        lines.append(f"Next step rule: {chain['action']['rule']}. Stage rule: {chain['stage']['rule']}. Trend rule: {chain['trend']['rule']}.")
        lines.append("Confidence rules: " + ", ".join(part["rule"] for part in chain["confidence"]) + ".")
    if draft:
        cited = ", ".join(record["id"] for record in draft.get("records") or []) or "none"
        asked = ", ".join(question["id"] for question in draft.get("open_questions") or []) or "none"
        lines.append(f"AI draft: {draft.get('status')}. Records cited: {cited}. Questions cited: {asked}.")
        if draft.get("problems"):
            lines.append(f"Why it was not shown: {draft['problems']}.")
    return {"lines": lines, "facts": facts([item["text"] for item in said])}


def fresh(info: dict, row: dict, review: str) -> list[str]:
    """What the files added on Open data hold for this company, and what is different because of them; a company
    whose only new record is a note written on its page says so under Write back instead."""
    from dashboard import write_back
    from dashboard.views.today import fresh_line, fresh_words

    if not (info.get("fresh") or info.get("from_files")):
        return []
    out = []
    for item in book.fresh_for(info, [row], review, book.before_files(review)):
        if not [name for name in item["labels"] if name != write_back.label()]:
            continue
        then = book.before_date(review)
        on_day = f", as of {ui.long_date(then)}" if then != review else ""
        compared = f" Compared with the list {fresh_words(item['labels'])[1]}{on_day}." if item["before"] is not None else ""
        out.append(f"From the files that were added ({name_list(item['labels'])}). {fresh_line(item, review)}{compared}")
    return out


def proof(conn, row: dict, review: str, info: dict) -> dict:
    """Every tab of Background and proof for one company on one review date."""
    from dashboard import spend, write_back

    account_id = row["account_id"]
    written = {note["record_id"] for note in write_back.notes_on(conn, account_id, review)}
    said = statements(conn, account_id, review)
    chain = trace(conn, account_id, review)
    draft = ai_draft(conn, account_id, review)
    from dashboard.queries import account_tones

    known = [ui.plain(item["text"]) for item in said if item["kind"] == "KNOWN"]
    inferred = [ui.plain(item["text"]) for item in said if item["kind"] == "INFERRED"]
    return {
        "title": TITLE,
        "fresh": fresh(info, row, review),
        "tabs": TABS,
        "time_line": time_line(conn, account_id, review, written),
        "people": people(conn, account_id, review),
        "tone": tone(conn, account_id, review, account_tones(conn, review).get(account_id)),
        "priority": priority(conn, row, review),
        "how": how(conn, account_id, review, chain, draft),
        "history": history(conn, account_id, review, written),
        "facts": {
            "known_title": f"On the record: {len(known)} facts",
            "known": facts(known),
            "caveat": COPY["notes_caveat"],
            "inferred_title": f"Inferred by the rules: {len(inferred)} conclusions",
            "inferred": facts(inferred),
            "none": NONE,
        },
        "team": team(row, chain, draft, said),
        "spend": spend.company(conn, account_id, review),
    }
