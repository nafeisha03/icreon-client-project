"""Marketing spend on each company: a written rule, an estimate, never a cause.

The files hold one budget for each marketing program (programs.csv) and every touch of a program on a company (a
signal that names the program). They do not hold what was spent on one company, so that figure can only be an
estimate by a rule. The rule (config/marketing_measures.yaml, company_share): each program's whole budget on file
is shared equally among the companies the program reached by the review date; a company's figure is the sum of its
shares. A company is reached when a signal of the program about it had happened and had arrived by the review date,
the same test the marketing measures use (queries.program_touches).

What it is not: it is not what a company cost, and it never shows that a program caused a sale (AGENTS.md rule 4).
The budget on file is the whole budget, not the spend by the date, so on an early date it is shared among fewer
companies. A program that has reached no company yet is shared out to nobody. Nothing here chooses a stage, a step
or an order of work, and no model is called.
"""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.text import stage_label

TITLE = "Marketing spend on this company"
ALL_TITLE = "Marketing spend by company"
TAG = "Estimate"
RULE = "Each program's whole budget on file is shared equally among the companies it reached by this date."
NOT = "It is an estimate by that rule. It is not what the company cost, and it does not show that a program caused a sale."
REACHED_NOTE = "A company is reached when the program has a recorded touch on it by this date, also one after the company moved forward, so this count can be higher than the one in the programs table."
EMPTY = "No marketing program has a recorded touch on this company by this date."
HEAD = ["Program", "Budget", "Companies reached", "Share"]
ALL_HEAD = ["Company", "Stage", "Programs", "Share"]


def rule(cfg: dict | None = None) -> str:
    """The rule in force. Only "equal" is written; any other word is an error, never a silent default."""
    conf = (cfg or load_all())["marketing_measures"].get("company_share") or {}
    found = str(conf.get("rule") or "")
    if found != "equal":
        raise ValueError(f'config/marketing_measures.yaml: company_share.rule is "{found}"; the only rule written is "equal".')
    return found


def money(amount: float) -> str:
    return f"${round(amount):,}"


def shares(conn, review: str) -> dict[str, dict]:
    """Every company's share on one review date:
    {account_id: {"total": dollars, "parts": [{"program_id", "name", "budget", "reached", "share", "touches",
    "first", "last"}]}}, a company's parts in the order of the share, largest first, then the program's name."""
    rule()
    programs = {row["program_id"]: dict(row) for row in conn.execute("SELECT program_id, program_name, spend FROM programs")}
    touched: dict[str, list[dict]] = {}
    for row in conn.execute(
        """
        SELECT g.program_id, g.account_id, COUNT(*) AS touches,
               MIN(substr(g.occurred_at, 1, 10)) AS first_touch, MAX(substr(g.occurred_at, 1, 10)) AS last_touch
        FROM signals g
        JOIN accounts a ON a.account_id = g.account_id
        WHERE g.program_id IS NOT NULL AND g.program_id != '' AND g.occurred_at != '' AND g.received_at != ''
          AND substr(g.occurred_at, 1, 10) <= ? AND substr(g.received_at, 1, 10) <= ?
        GROUP BY g.program_id, g.account_id
        """,
        (review, review),
    ):
        if row["program_id"] in programs:
            touched.setdefault(row["program_id"], []).append(dict(row))
    out: dict[str, dict] = {}
    for program_id, rows in touched.items():
        program = programs[program_id]
        budget = int(program["spend"] or 0)
        share = budget / len(rows)
        for row in rows:
            out.setdefault(row["account_id"], {"total": 0.0, "parts": []})["parts"].append(
                {
                    "program_id": program_id,
                    "name": program["program_name"],
                    "budget": budget,
                    "reached": len(rows),
                    "share": share,
                    "touches": int(row["touches"]),
                    "first": row["first_touch"],
                    "last": row["last_touch"],
                }
            )
    for found in out.values():
        found["parts"].sort(key=lambda part: (-part["share"], part["name"]))
        found["total"] = sum(part["share"] for part in found["parts"])
    return out


def company(conn, account_id: str, review: str) -> dict:
    """One company's share as plain data for its page (Background and proof)."""
    found = shares(conn, review).get(account_id)
    out: dict = {"title": TITLE, "tag": TAG, "line": "", "head": HEAD, "rows": [], "total": "", "notes": [f"{RULE} {NOT}", REACHED_NOTE], "empty": ""}
    if not found:
        return out | {"empty": EMPTY}
    count = len(found["parts"])
    out["total"] = money(found["total"])
    out["line"] = f"About {out['total']} of the marketing budgets, from {count} {'program' if count == 1 else 'programs'}."
    out["rows"] = [{"id": part["program_id"], "name": part["name"], "budget": money(part["budget"]), "reached": part["reached"], "share": money(part["share"])} for part in found["parts"]]
    return out


def for_companies(conn, review: str, rows: list[dict]) -> dict:
    """The share of each of these companies (a person's own, or every company), the largest first and then by
    name: for the partners' page and its sheet. Each figure is the one the company's own page shows."""
    found = shares(conn, review)
    budgets = sum(int(row["spend"] or 0) for row in conn.execute("SELECT spend FROM programs"))
    lines = []
    for row in rows:
        mine = found.get(row["account_id"])
        lines.append(
            {
                "account_id": row["account_id"],
                "name": row["account_name"],
                "label": stage_label(row["stage"]) if row.get("stage") else "",
                "programs": len(mine["parts"]) if mine else 0,
                "amount": mine["total"] if mine else 0.0,
                "share": money(mine["total"]) if mine else "$0",
            }
        )
    lines.sort(key=lambda line: (-line["amount"], line["name"]))
    total = sum(line["amount"] for line in lines)
    count = len(lines)
    return {
        "title": ALL_TITLE,
        "tag": TAG,
        "line": f"About {money(total)} of the {money(budgets)} in marketing budgets is shared out to {'this 1 company' if count == 1 else f'these {count} companies'}.",
        "head": ALL_HEAD,
        "rows": lines,
        "notes": [f"{RULE} {NOT}"],
    }
