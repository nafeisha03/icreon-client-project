"""Which notes reader is on. Off never imports a provider package."""

from __future__ import annotations

import os

MODES = ("off", "saved", "live")
# CALDER_AI_STEPS=reader narrows a live run to the notes reader: the adviser replays its saved drafts and sends
# nothing. The page's "Read the new notes with AI" sets it, so the cost it showed is the whole cost.
STEPS = "CALDER_AI_STEPS"


def mode(step: str | None = None) -> str:
    value = (os.environ.get("CALDER_AI") or "off").strip().lower()
    if value not in MODES:
        return "off"
    if value == "live" and step == "adviser" and (os.environ.get(STEPS) or "").strip().lower() == "reader":
        return "saved"
    return value
