"""Read notes with the phrase list. Paraphrases are missed on purpose.

A known phrase is a fact only when the sentence states it. A sentence that doubts it ("maybe"),
denies it ("we do not have a verbal yes yet") or ties it to a condition ("if the budget is
approved") is kept as a finding and makes no signal. The words are in config/notes_phrases.yaml.
"""

from __future__ import annotations

import re

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.util import dumps, loads


def run(conn) -> None:
    cfg = load_all()
    phrases = sorted(cfg["notes_phrases"]["phrases"], key=lambda row: len(row["phrase"]), reverse=True)
    doubt = cfg["notes_phrases"]["doubt_words"]
    guard = guard_settings(cfg)
    model = cfg["signal_by_id"]
    rows = conn.execute(
        """
        SELECT r.*, m.account_id, m.confidence AS match_confidence
        FROM records r
        JOIN identity_matches m ON m.record_id = r.record_id
        WHERE r.record_type = 'note' AND m.account_id IS NOT NULL
        """
    ).fetchall()
    next_id = conn.execute("SELECT COALESCE(MAX(signal_id), 0) FROM signals").fetchone()[0] + 1
    signals = []
    findings = []
    for row in rows:
        row = dict(row)
        attrs = loads(row["attributes_json"])
        body = attrs.get("note_body") or ""
        matched_any = False
        hedged_any = False
        for sentence in _sentences(body):
            phrase = _longest(sentence, phrases)
            if not phrase:
                continue
            held = "hedged" if _doubt(sentence, doubt) else held_back(sentence, phrase["phrase"], guard)
            if held:
                # hedged, denied or conditional: the phrase is there, the fact is not. No signal.
                hedged_any = True
                findings.append(
                    {
                        "record_id": row["record_id"],
                        "account_id": row["account_id"],
                        "note_id": attrs.get("source_id") or "",
                        "occurred_at": row.get("occurred_at"),
                        "category": held,
                        "phrase": phrase["phrase"],
                        "signal_type": phrase["signal"],
                        "sentence": sentence.strip(),
                    }
                )
                continue
            matched_any = True
            signal_type = phrase["signal"]
            meta = model.get(signal_type, {})
            findings.append(
                {
                    "record_id": row["record_id"],
                    "account_id": row["account_id"],
                    "note_id": attrs.get("source_id") or "",
                    "occurred_at": row.get("occurred_at"),
                    "category": "matched",
                    "phrase": phrase["phrase"],
                    "signal_type": signal_type,
                    "sentence": sentence.strip(),
                }
            )
            if signal_type not in model:
                continue
            signals.append(
                {
                    "signal_id": next_id,
                    "account_id": row["account_id"],
                    "record_id": row["record_id"],
                    "opportunity_id": row.get("opportunity_id") or None,
                    "signal_type": signal_type,
                    "occurred_at": row.get("occurred_at"),
                    "received_at": row.get("received_at"),
                    "program_id": None,
                    "person_name": row.get("person_name"),
                    "role": row.get("role"),
                    "match_confidence": row.get("match_confidence") or "confident",
                    "counts_for_stage": 1 if meta.get("counts_for_stage") else 0,
                    "source_file": "notes.csv",
                    "summary": (meta.get("known") or "Note.").replace("{date}", row.get("occurred_at") or ""),
                    "attributes_json": dumps({"detail": sentence.strip(), "loss_reason": "", "crm_stage": ""}),
                }
            )
            next_id += 1
        if not matched_any and not hedged_any and body.strip():
            findings.append(
                {
                    "record_id": row["record_id"],
                    "account_id": row["account_id"],
                    "note_id": attrs.get("source_id") or "",
                    "occurred_at": row.get("occurred_at"),
                    "category": "unmatched",
                    "phrase": "",
                    "signal_type": "",
                    "sentence": body.strip()[:240],
                }
            )
    insert_many(conn, "signals", signals)
    insert_many(conn, "notes_findings", findings)


def _sentences(body: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", body.strip())
    return [part for part in parts if part.strip()]


def _longest(sentence: str, phrases: list[dict]) -> dict | None:
    low = sentence.lower()
    for phrase in phrases:
        if phrase["phrase"] in low:
            return phrase
    return None


def _doubt(sentence: str, words: list[str]) -> bool:
    low = sentence.lower()
    for word in words:
        if " " in word:
            if word in low:
                return True
        elif re.search(rf"\b{re.escape(word)}\b", low):
            return True
    return False


def guard_settings(cfg: dict) -> dict:
    """The words that hold a known phrase back. The denial words are the AI reader's negation words."""
    settings = cfg["notes_phrases"]
    return {
        "denial": {str(word).lower() for word in (cfg.get("ai_reader") or {}).get("negation_words") or []},
        "window": int(settings.get("denial_window") or 4),
        "other_party": [str(cue).lower() for cue in settings.get("other_party_cues") or []],
        "condition": [str(cue).lower() for cue in settings.get("condition_words") or []],
    }


def held_back(sentence: str, phrase: str, guard: dict) -> str:
    """"denied", "conditional" or "" for a sentence that holds a known phrase.

    denied       a denial word within the window before the phrase, or "not ours" after it
    conditional  a condition word before the phrase
    Words inside the phrase itself are not looked at: "they are not interested" is a phrase.
    A semicolon starts a new statement, as in the AI reader's checker.
    """
    low = _plain(sentence)
    start = low.find(phrase)
    if start < 0:
        return ""
    before = low[low.rfind(";", 0, start) + 1 : start]
    if any(word in guard["denial"] for word in _words(before)[-guard["window"] :]):
        return "denied"
    after = low[start + len(phrase) :]
    if any(_has_cue(after, cue) for cue in guard["other_party"]):
        return "denied"
    if any(_has_cue(before, cue) for cue in guard["condition"]):
        return "conditional"
    return ""


def _plain(text: str) -> str:
    """Lower case, with curly apostrophes made straight so that can’t reads as can't."""
    return text.lower().replace("’", "'").replace("‘", "'")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text)


def _has_cue(text: str, cue: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9']){re.escape(cue)}(?![a-z0-9'])", text))
