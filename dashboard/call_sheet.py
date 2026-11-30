"""Prepare the call: one page to print or download for the company that is open.

It holds only what the company's page already shows on the chosen review date: the next step, who to
call and why, the dated records behind that step, the questions to confirm, the decision makers, and
the last messages with their tone. Nothing is added, nothing is decided, and no model is called.
"""

from __future__ import annotations

import html
import re

from calder_abm.config_loader import load_all
from dashboard import ui
from dashboard.queries import account_tones, contacts, statements, tone_texts, trace

CLOSED_STAGES = ("Signed Agreement", "Lost")
MAX_FACTS = 6
MAX_PEOPLE = 8
MAX_MESSAGES = 3

STYLE = """
* { box-sizing: border-box; }
body { font-family: -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color: #1a2230; margin: 0; background: #f4f5f7; font-size: 13.5px; line-height: 1.45; }
.sheet { background: #fff; max-width: 820px; margin: 18px auto; padding: 30px 36px 26px; border: 1px solid #d8dde3; }
.top { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; border-bottom: 2px solid #123450; padding-bottom: 10px; margin-bottom: 14px; }
.kind { font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase; color: #5f6b7a; margin: 0 0 2px; }
h1 { font-size: 26px; margin: 0 0 4px; letter-spacing: -0.01em; }
.state { margin: 0; color: #1e4a6e; font-weight: 600; }
.meta { text-align: right; color: #5f6b7a; font-size: 12.5px; margin: 0; }
.meta b { color: #1a2230; font-weight: 600; }
.step { background: #123450; color: #f3f6f9; padding: 16px 20px; border-radius: 5px; margin: 0 0 16px; }
.step .label { font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase; color: #a9bfd3; margin: 0 0 4px; }
.step .action { font-size: 20px; font-weight: 600; margin: 0 0 6px; color: #fff; line-height: 1.25; }
.step p { margin: 0 0 3px; }
.step .why { color: #dbe5ee; }
.cols { display: grid; grid-template-columns: 1.15fr 1fr; gap: 0 28px; }
h2 { font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase; color: #1e4a6e; margin: 0 0 6px; padding-bottom: 4px; border-bottom: 1px solid #d8dde3; }
section { margin: 0 0 16px; break-inside: avoid; }
ul { list-style: none; margin: 0; padding: 0; }
li { padding: 4px 0; border-bottom: 1px solid #eef0f3; }
li:last-child { border-bottom: 0; }
.when { color: #5f6b7a; }
.soft { color: #5f6b7a; font-size: 12.5px; }
.ask li { padding-left: 22px; position: relative; }
.ask li::before { content: ""; position: absolute; left: 0; top: 7px; width: 12px; height: 12px; border: 1.5px solid #5f6b7a; border-radius: 2px; }
.lines { border: 1px solid #d8dde3; border-radius: 5px; padding: 6px 14px 14px; }
.lines div { border-bottom: 1px solid #c9d0d8; height: 26px; }
.foot { color: #5f6b7a; font-size: 11.5px; border-top: 1px solid #d8dde3; padding-top: 8px; margin: 4px 0 0; }
.print { text-align: right; max-width: 820px; margin: 14px auto -6px; }
.print button { font: inherit; padding: 6px 16px; border: 1px solid #123450; background: #123450; color: #fff; border-radius: 5px; cursor: pointer; }
@page { size: letter; margin: 12mm; }
@media print {
  body { background: #fff; font-size: 11.5px; line-height: 1.38; }
  .sheet { border: 0; margin: 0; padding: 0; max-width: none; }
  .print { display: none; }
  .step { -webkit-print-color-adjust: exact; print-color-adjust: exact; padding: 12px 16px; margin-bottom: 12px; }
  .step .action { font-size: 17px; }
  h1 { font-size: 22px; }
  section { margin-bottom: 11px; }
  li { padding: 3px 0; }
  .lines div { height: 21px; }
}
"""


def _e(text) -> str:
    return html.escape(str(text if text is not None else ""))


def file_name(account_name: str, review: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "-", account_name or "company").strip("-") or "company"
    return f"Call-sheet-{safe}-{review}.html"


def content(conn, row: dict, review: str) -> dict:
    """What the sheet holds, as plain data. Every item is one the company's page shows on this date."""
    rules = load_all()["tone"]
    account_id = row["account_id"]
    said = statements(conn, account_id, review)
    questions = [] if row["stage"] in CLOSED_STAGES else list(dict.fromkeys(ui.plain(item["text"]) for item in said if item["kind"] == "UNKNOWN"))
    chain = trace(conn, account_id, review) or {}
    part = chain.get("action") or {}
    facts = [
        {"when": ui.long_date(record["occurred_at"]), "what": record["label"], "quote": record.get("quote") or "", "basis": record.get("basis") or ""}
        for record in part.get("records") or []
    ]
    people = [person for person in contacts(conn, account_id, review) if person["decision_maker"]]
    tone = account_tones(conn, review).get(account_id) or {}
    texts = tone_texts(conn, account_id, review, int(rules["window_days"])) if tone.get("readings") else []
    if tone.get("basis") == "client":
        texts = [text for text in texts if text["source"] == "client_reply"] + [text for text in texts if text["source"] != "client_reply"]
    channel = row["channel"] if row.get("channel") and row["channel"] != "None" else ""
    return {
        "company": row["account_name"],
        "state": [row["label"], row["trend"], f"{row['confidence']} confidence", row["attention"]],
        "step": row["title"] or "No action was chosen.",
        "who": row["who"] or "Not named",
        "channel": channel,
        "why": row["reason"] or "",
        "facts": facts[:MAX_FACTS],
        "more_facts": int(part.get("more") or 0) + max(0, len(facts) - MAX_FACTS),
        "no_fact": part.get("no_record") or "",
        "questions": questions,
        "people": [
            {
                "name": person["person_name"],
                "role": person["role"] or "Role not recorded",
                "tags": [
                    tag
                    for tag, on in (
                        ("not seen by marketing", person["influential"] and not person["seen_by_marketing"]),
                        ("stale contact", person["stale"]),
                        (f"left {ui.long_date(person['left_date'])}" if person["left_date"] else "", bool(person["left_date"])),
                    )
                    if on
                ],
            }
            for person in people[:MAX_PEOPLE]
        ],
        "more_people": max(0, len(people) - MAX_PEOPLE),
        "tone_summary": (
            f"Tone: {tone['tone'].lower()}, {tone['direction'].lower()}. {tone['readings']} {'text was' if tone['readings'] == 1 else 'texts were'} read."
            if tone.get("direction")
            else (tone.get("tone") or "")
        ),
        "messages": [
            {
                "when": ui.long_date(text["occurred_at"]),
                "by": (rules["labels"].get(text["source"], text["source"]))
                + (f" ({', '.join(bit for bit in (text.get('person_name'), text.get('role')) if bit)})" if text["source"] == "client_reply" and text.get("person_name") else ""),
                "tone": text["tone"],
                "body": text["body"],
            }
            for text in texts[:MAX_MESSAGES]
        ],
        "tone_caveat": "A reading of the words, not evidence." if tone.get("readings") else "",
    }


def build(conn, row: dict, review: str, prepared_for: str = "") -> str:
    """The call sheet as one HTML page that prints on one sheet of paper."""
    sheet = content(conn, row, review)
    who = _e(sheet["who"]) + (f" · {_e(sheet['channel'])}" if sheet["channel"] else "")
    facts = "".join(
        f'<li><span class="when">{_e(fact["when"])}</span> · <b>{_e(fact["what"])}</b>'
        + (f" “{_e(fact['quote'])}”" if fact["quote"] else "")
        + (f' <span class="soft">({_e(fact["basis"])})</span>' if fact["basis"] else "")
        + "</li>"
        for fact in sheet["facts"]
    )
    if sheet["more_facts"]:
        facts += f'<li class="soft">{sheet["more_facts"]} earlier records also support this step. They are on the company\'s page.</li>'
    if not facts:
        facts = f'<li class="soft">{_e(sheet["no_fact"] or "No record is cited for this step.")}</li>'
    questions = "".join(f"<li>{_e(question)}</li>" for question in sheet["questions"]) or '<li class="soft" style="padding-left:0">No open question is on the page for this company.</li>'
    people = "".join(
        f'<li><b>{_e(person["name"])}</b> · {_e(person["role"])}' + (f' <span class="soft">({_e(", ".join(person["tags"]))})</span>' if person["tags"] else "") + "</li>"
        for person in sheet["people"]
    )
    if sheet["more_people"]:
        people += f'<li class="soft">and {sheet["more_people"]} more on the company\'s page</li>'
    if not people:
        people = '<li class="soft">No decision maker is named on the record.</li>'
    messages = "".join(
        f'<li><span class="when">{_e(message["when"])} · {_e(message["by"])} · {_e(message["tone"])}</span><br>“{_e(message["body"])}”</li>' for message in sheet["messages"]
    )
    if not messages:
        messages = '<li class="soft">No message was read for the tone on this date.</li>'
    tone_note = (f'<p class="soft" style="margin:6px 0 0">{_e(sheet["tone_summary"])} {_e(sheet["tone_caveat"])}</p>') if sheet["tone_summary"] else ""
    lines = "".join("<div></div>" for _ in range(4))
    prepared = f"Prepared for <b>{_e(prepared_for)}</b><br>" if prepared_for else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Call sheet: {_e(sheet["company"])}, {_e(ui.long_date(review))}</title>
<style>{STYLE}</style>
</head>
<body>
<div class="print"><button type="button" onclick="window.print()">Print this sheet</button></div>
<div class="sheet">
  <div class="top">
    <div>
      <p class="kind">Call sheet</p>
      <h1>{_e(sheet["company"])}</h1>
      <p class="state">{_e(" · ".join(part for part in sheet["state"] if part))}</p>
    </div>
    <p class="meta">Calder Hollis · AI Assurance and Controls<br>{prepared}As of <b>{_e(ui.long_date(review))}</b></p>
  </div>
  <div class="step">
    <p class="label">The next step</p>
    <p class="action">{_e(sheet["step"])}</p>
    <p><b>{who}</b></p>
    <p class="why">{_e(sheet["why"])}</p>
  </div>
  <div class="cols">
    <div>
      <section><h2>The records behind this step</h2><ul>{facts}</ul></section>
      <section><h2>Questions to confirm on the call</h2><ul class="ask">{questions}</ul></section>
    </div>
    <div>
      <section><h2>Decision makers</h2><ul>{people}</ul></section>
      <section><h2>The last messages, and their tone</h2><ul>{messages}</ul>{tone_note}</section>
    </div>
  </div>
  <section><h2>What happened on the call</h2><div class="lines">{lines}</div></section>
  <p class="foot">Everything on this sheet is on the company's page in the dashboard, as of the date above. It was put together by written rules, not by AI, and it decides nothing. The companies and records are synthetic.</p>
</div>
</body>
</html>
"""
