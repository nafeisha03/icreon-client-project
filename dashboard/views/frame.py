"""What every page shares: the firm's name, the person who is signed in, their pages, and the one line that is
said on every page. The Streamlit dashboard shows the same words (app.py)."""

from __future__ import annotations

from dashboard import access

FIRM = "Calder Hollis"
LINE = "AI Assurance and Controls · account intelligence"
# Said once on every page, instead of under every table.
ALWAYS = (
    "Counts of what happened, not a forecast. "
    "Attention points add up written rules to say who to look at first; they are not a probability."
)
# The React pages say the first sentence; the whole of it is what the line says when it is pointed at.
ALWAYS_SHORT = "Counts of what happened, not a forecast."
# The account leader's first page. It was called "My Monday" until November 19, 2026; the modules that build it
# keep that name (dashboard/views/monday.py, the settings key my_monday, the addresses under /api/monday).
TODAY = "Today"
# Each page's address in the React app. Every page a role can list in config/roles.yaml has one.
SLUGS = {
    TODAY: "today",
    "Pipeline": "pipeline",
    "Account": "account",
    "Overview": "overview",
    "For the partners": "partners",
    "Marketing": "marketing",
    "Open data": "open-data",
}


def firm() -> dict:
    return {"name": FIRM, "line": LINE}


def person(user: dict) -> dict:
    """Who is signed in, as the pages name them. Never the passcode."""
    name = user.get("name") or ""
    return {"id": user["id"], "name": name, "first_name": name.split(" ")[0], "role": access.role_label(user)}


def pages(user: dict) -> list[dict]:
    """The person's pages, in their role's order; the first is the one they land on."""
    return [{"name": name, "slug": SLUGS[name]} for name in access.pages(user) if name in SLUGS]


def back(user: dict) -> dict | None:
    """The way back from a company's page: to the person's list of companies. Today when it is theirs, or else
    Pipeline, or else the first page they have."""
    theirs = [name for name in access.pages(user) if name in SLUGS]
    if not theirs:
        return None
    name = next((wanted for wanted in (TODAY, "Pipeline") if wanted in theirs), theirs[0])
    return {"label": f"Back to {name}", "slug": SLUGS[name]}


def may(user: dict) -> dict:
    """What the person may do, beyond reading their pages. The service checks these again on every request."""
    return {
        "write": access.can_write(user),
        "ask": access.can_ask(user),
        "add": access.can_add(user),
        "start_again": access.can_start_again(user),
        "export": access.can_export(user),
    }
