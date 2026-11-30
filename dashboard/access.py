"""Who is signed in and what they may see. Rules live in config/roles.yaml.

This is a prototype sign-in for a demonstration: one view per kind of user. It is not real security;
the passcodes sit in the config file in plain text.
"""

from __future__ import annotations

import hmac

from calder_abm.config_loader import load_all


def _cfg() -> dict:
    return load_all()["roles"]


def users() -> list[dict]:
    return list(_cfg().get("users") or [])


def offered() -> list[dict]:
    """The people the sign-in screen offers (sign_in.offer in config/roles.yaml): everyone, or the ids
    listed there. CALDER_SIGN_IN (all, or ids with commas) overrides the setting; the tests use it."""
    import os

    setting = os.environ.get("CALDER_SIGN_IN")
    offer = [part.strip() for part in setting.split(",") if part.strip()] if setting else (_cfg().get("sign_in") or {}).get("offer", "all")
    if offer in ("all", ["all"]) or not offer:
        return users()
    chosen = [user for user in users() if user["id"] in offer]
    return chosen or users()


def role(user: dict) -> dict:
    return (_cfg().get("roles") or {}).get(user.get("role") or "", {})


def role_label(user: dict) -> str:
    return role(user).get("label") or user.get("role") or ""


def find(user_id: str | None) -> dict | None:
    return next((user for user in users() if user["id"] == user_id), None)


def check(user_id: str | None, passcode: str | None) -> dict | None:
    """The user when the passcode matches, else None."""
    user = find(user_id)
    if not user:
        return None
    if hmac.compare_digest(str(passcode or "").encode(), str(user.get("passcode") or "").encode()) and user.get("passcode"):
        return user
    return None


def pages(user: dict) -> list[str]:
    return list(role(user).get("pages") or [])


def scope(user: dict) -> str:
    """own, all or none: which companies this user sees one by one."""
    return role(user).get("accounts") or "none"


def can_export(user: dict) -> bool:
    return bool(role(user).get("export"))


def can_ask(user: dict) -> bool:
    """May this user ask the AI about a company's record? See dashboard/ask.py."""
    return bool(role(user).get("ask_ai"))


def can_write(user: dict) -> bool:
    """May this user write a note on a company's page? Only on their own companies; see write_back.may_write."""
    return bool(role(user).get("write_notes"))


def can_add(user: dict) -> bool:
    """May this user add an export to the account list from their first page? The data admin adds on Open data."""
    return bool(role(user).get("add_files"))


def sees_practice(user: dict) -> bool:
    """On "For the partners": does this user see the whole practice's totals (signed against the goal, and the
    marketing programs)? Management always does. An account leader does when the role says so; the totals
    are counts and name no company."""
    return scope(user) == "all" or bool(role(user).get("practice_totals"))


def can_start_again(user: dict) -> bool:
    """Does this user have "Start again" in the sidebar (take every added file off the list)?"""
    return bool(role(user).get("start_again"))


def owns(user: dict, owner: str | None) -> bool:
    return bool(owner) and owner.strip().lower() == (user.get("name") or "").strip().lower()


def visible(user: dict, rows: list[dict]) -> list[dict]:
    """The companies this user may open. An account leader gets only the ones whose owner is them."""
    kind = scope(user)
    if kind == "all":
        return rows
    if kind == "own":
        return [row for row in rows if owns(user, row.get("owner"))]
    return []
