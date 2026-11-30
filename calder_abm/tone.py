"""Tone of the words in client messages and notes, read with the written word list in config/tone.yaml.

A reading, not evidence. Nothing here feeds a stage, a trend, a confidence level, the attention points
or the next step: this module only writes tone_readings and account_tone, and no rule reads them.
No model is called.
"""

from __future__ import annotations

import re

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.util import add_days, dumps, loads, long_date

SOURCES = {"client_reply": "reply_body", "note": "note_body"}
_WORD = re.compile(r"[a-z0-9']+")
_SENTENCE = re.compile(r"[.!?;:\n]+")


def read_text(body: str, cfg: dict | None = None) -> dict:
    """One text: the listed words found in it, and Positive, Negative, Mixed or Neutral."""
    rules = (cfg or load_all())["tone"]
    negations = set(rules["negations"])
    reach = int(rules["negation_reach"])
    found = {"positive": [], "negative": []}
    # One sentence at a time, so a "no" in one sentence never reaches a word in the next.
    for sentence in _SENTENCE.split((body or "").lower().replace("’", "'")):
        words = _WORD.findall(sentence)
        taken: set[int] = set()
        for side in ("negative", "positive"):  # negative first, so "not convinced" and "no update" are read whole
            for phrase in sorted(rules[side], key=lambda item: -len(item.split())):
                parts = phrase.lower().split()
                for start in range(len(words) - len(parts) + 1):
                    span = range(start, start + len(parts))
                    if words[start:start + len(parts)] != parts or any(i in taken for i in span):
                        continue
                    taken.update(span)
                    negated = any(word in negations for word in words[max(0, start - reach):start]) and parts[0] not in negations
                    if not negated:
                        found[side].append(phrase)
                    elif side == "positive":
                        found["negative"].append("not " + phrase)
                    # a negated negative ("no concerns") counts as nothing
    pos, neg = len(found["positive"]), len(found["negative"])
    if pos and neg and pos == neg:
        tone = "Mixed"
    elif pos > neg:
        tone = "Positive"
    elif neg > pos:
        tone = "Negative"
    else:
        tone = "Neutral"
    return {"tone": tone, "score": pos - neg, "positive": found["positive"], "negative": found["negative"]}


def read(conn) -> int:
    """Read every client message and note that is linked to a company. Once per build."""
    cfg = load_all()
    rows = conn.execute(
        """
        SELECT r.*, m.account_id, m.confidence AS match_confidence
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type IN ('client_reply', 'note') AND m.account_id IS NOT NULL
        ORDER BY r.record_id
        """
    ).fetchall()
    readings = []
    for row in rows:
        row = dict(row)
        attrs = loads(row["attributes_json"])
        body = (attrs.get(SOURCES[row["record_type"]]) or "").strip()
        if not body:
            continue
        result = read_text(body, cfg)
        readings.append(
            {
                "record_id": row["record_id"],
                "account_id": row["account_id"],
                "source": "client_reply" if row["record_type"] == "client_reply" else "our_note",
                "source_id": attrs.get("source_id") or "",
                "source_file": row["source_file"],
                "occurred_at": row.get("occurred_at"),
                "received_at": row.get("received_at"),
                "person_name": row.get("person_name") or "",
                "role": row.get("role") or "",
                "probable": 1 if row["match_confidence"] == "probable" else 0,
                "body": body,
                "tone": result["tone"],
                "score": result["score"],
                "positive_words": dumps(result["positive"]),
                "negative_words": dumps(result["negative"]),
            }
        )
    insert_many(conn, "tone_readings", readings)
    return len(readings)


def _sign(score: int) -> int:
    return (score > 0) - (score < 0)


def assess(readings: list[dict], review: str, cfg: dict | None = None) -> dict:
    """A company's tone on a review date, from the texts that had happened and arrived in the window."""
    rules = (cfg or load_all())["tone"]
    window = int(rules["window_days"])
    start = add_days(review, -window)
    used = [
        row for row in readings
        if row.get("occurred_at") and row.get("received_at")
        and start < row["occurred_at"][:10] <= review and row["received_at"][:10] <= review
    ]
    used.sort(key=lambda row: (row["occurred_at"], row.get("reading_id") or row.get("record_id") or 0))
    client_texts = [row for row in used if row["source"] == "client_reply"]
    clients = len(client_texts)
    minimum = int(rules["min_readings"])
    when = long_date(review)
    counted = f"{len(used)} {'text was' if len(used) == 1 else 'texts were'} read ({clients} from the client, {len(used) - clients} of our own notes)"
    if len(used) < minimum:
        return {
            "tone": rules["labels"]["too_little"], "direction": "", "basis": "", "readings": len(used), "client_readings": clients,
            "summary": f"In the {window} days before {when}, {counted}. That is too little to say what the tone is.",
        }
    # What the client wrote says more than what we wrote. With enough client messages, only those are used.
    if clients >= minimum:
        basis, texts, based = "client", client_texts, "It is read from the client's own messages"
    else:
        basis, texts, based = "all", used, "It is read from all of them, our own notes included, because the client wrote fewer than " + str(minimum)
    signs = [_sign(row["score"]) for row in texts]
    average = sum(signs) / len(signs)
    threshold = float(rules["tone_threshold"])
    if average >= threshold:
        tone = "Positive"
    elif average <= -threshold:
        tone = "Negative"
    elif any(row["tone"] in {"Positive", "Mixed"} for row in texts) and any(row["tone"] in {"Negative", "Mixed"} for row in texts):
        tone = "Mixed"
    else:
        tone = "Neutral"
    earlier = sum(signs[:-1]) / len(signs[:-1])
    change = signs[-1] - earlier
    step = float(rules["direction_step"])
    if change <= -step:
        direction, said = "Cooling", "the newest one is less positive than the ones before it"
    elif change >= step:
        direction, said = "Warming", "the newest one is more positive than the ones before it"
    else:
        direction, said = "Steady", "the newest one reads like the ones before it"
    return {
        "tone": tone, "direction": direction, "basis": basis, "readings": len(used), "client_readings": clients,
        "summary": f"In the {window} days before {when}, {counted}. The tone is {tone.lower()} and {direction.lower()}: {said}. {based}.",
    }


def run(conn, review: str) -> None:
    """Write each company's tone for one review date."""
    cfg = load_all()
    by_account: dict[str, list[dict]] = {}
    for row in conn.execute("SELECT * FROM tone_readings ORDER BY reading_id"):
        by_account.setdefault(row["account_id"], []).append(dict(row))
    rows = []
    for account_id, readings in by_account.items():
        if not any(row["occurred_at"] and row["occurred_at"][:10] <= review for row in readings):
            continue
        result = assess(readings, review, cfg)
        rows.append({"account_id": account_id, "review_date": review, **result})
    insert_many(conn, "account_tone", rows)
