"""Small pieces of wording that more than one page uses."""

from __future__ import annotations

import re

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def name_list(names: list[str], limit: int = 6) -> str:
    """Names in a sentence: "A, B and C", or "A, B, and 4 more" past the limit."""
    shown = names[:limit]
    more = len(names) - len(shown)
    if more > 0:
        return ", ".join(shown) + f", and {more} more"
    if len(shown) > 1:
        return ", ".join(shown[:-1]) + " and " + shown[-1]
    return shown[0] if shown else ""


def short_date(iso: str, newest: str) -> str:
    """"2026-11-30" as "Nov 30"; the year is added when it is not the year of the newest date shown with it."""
    year, month, day = (int(part) for part in iso[:10].split("-"))
    text = f"{MONTHS[month - 1]} {day}"
    return text if iso[:4] == newest[:4] else f"{text}, {year}"


def a_or_an(words: str) -> str:
    """"a meeting or call", "an email"."""
    return ("an " if words[:1].lower() in "aeiou" else "a ") + words


def long_dates(text: str) -> str:
    """A date written as 2026-10-20 is shown as October 20, 2026. Nothing else in the text is touched."""
    from dashboard import ui

    return re.sub(r"\b\d{4}-\d{2}-\d{2}\b", lambda found: ui.long_date(found.group(0)) or found.group(0), text or "")


# What each source file is, in a partner's words.
FILE_WORDS = {
    "crm_activities.csv": "meetings and calls",
    "crm_opportunities.csv": "deal updates",
    "firm_checks.csv": "firm checks",
    "notes.csv": "notes",
    "proposals.csv": "proposal steps",
    "email_events.csv": "emails",
    "content_events.csv": "webinars and downloads",
    "web_visits.csv": "website visits",
    "ad_events.csv": "ads",
    "event_attendance.csv": "events",
    "referrals.csv": "referrals",
    "billing.csv": "billing records",
    "market_context.csv": "news items",
    "crm_contacts.csv": "contact changes",
    "client_replies.csv": "client messages",
}
# The same, for one record.
FILE_WORD_ONE = {
    "crm_activities.csv": "meeting or call",
    "crm_opportunities.csv": "deal update",
    "firm_checks.csv": "firm check",
    "notes.csv": "note",
    "proposals.csv": "proposal step",
    "email_events.csv": "email",
    "content_events.csv": "webinar or download",
    "web_visits.csv": "website visit",
    "ad_events.csv": "ad",
    "event_attendance.csv": "event",
    "referrals.csv": "referral",
    "billing.csv": "billing record",
    "market_context.csv": "news item",
    "crm_contacts.csv": "contact change",
    "client_replies.csv": "client message",
}
# What a record is called on the day-by-day card when the rules made no sentence of their own for it.
RECORD_WORDS = {
    "client_replies.csv": "A message from the client arrived.",
    "notes.csv": "A note was written at the firm. The rules count no step from it.",
}


def plural(count: int, one: str, many: str) -> str:
    """"1 record", "5 records"."""
    return f"{count} {one if count == 1 else many}"
