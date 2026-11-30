"""Deterministic synthetic exports for the Calder Hollis prototype.

The seed lives in config/scenario.yaml. The same seed writes the same files.
Messy files keep the planted problems. The clean twin has the same facts
without those problems. The answer key is for evaluate.py and the tests.
"""

from __future__ import annotations

import csv
import hashlib
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from calder_abm.config_loader import load_all
from calder_abm.paths import data_root
from calder_abm.util import name_score, norm_name

REVIEWS = ["2025-05-12", "2025-11-11", "2026-05-12", "2026-11-11"]
FILES = [
    "target_accounts.csv",
    "crm_contacts.csv",
    "crm_opportunities.csv",
    "crm_activities.csv",
    "email_events.csv",
    "web_visits.csv",
    "event_attendance.csv",
    "ad_events.csv",
    "content_events.csv",
    "referrals.csv",
    "billing.csv",
    "firm_checks.csv",
    "proposals.csv",
    "notes.csv",
    "market_context.csv",
    "client_replies.csv",
]

# Each company has its own people. A name is picked from the company's number and the person's place in that
# company, with no random draw, so nothing else in the data moves when the lists change. The two lists have
# 47 and 53 names: two numbers with no common divisor, so every first-name and last-name pair below
# 47 x 53 = 2,491 is a different one, and no two contacts in the demonstration share a name.
# The names a story gives by hand (ABC Corp's Elena Voss and Jordan Hale, and four more) are not on the lists.
FIRST = [
    "Helen", "Omar", "Ruth", "Gavin", "Nadia", "Colin", "Irene", "Victor", "Grace", "Hugh", "Leah", "Peter", "Amara", "Seth",
    "Bianca", "Carlos", "Dalia", "Edwin", "Farah", "Owen", "Ingrid", "Jamal", "Keiko", "Lucas", "Mei", "Simon", "Nora",
    "Rafael", "Sana", "Tariq", "Uma", "Felix", "Vera", "Xavier", "Wendy", "Yusuf", "Zoe", "Anton", "Beatrice", "Caleb",
    "Diane", "Henrik", "Esther", "Kofi", "Gloria", "Quentin", "Rosa",
]
LAST = [
    "Cho", "Ward", "Ng", "Patel", "Brooks", "Adler", "Kim", "Santos", "Doyle", "Frost", "Ibarra", "Quan", "Berg", "Meyer",
    "Abbott", "Banerjee", "Castillo", "Dawson", "Eze", "Fischer", "Greene", "Haddad", "Ito", "Jensen", "Kowalski", "Lambert",
    "Mbeki", "Novak", "Osei", "Petrov", "Qureshi", "Rossi", "Silva", "Tanaka", "Ueda", "Vargas", "Walsh", "Xu", "Yilmaz",
    "Zamora", "Archer", "Bell", "Clarke", "Duarte", "Engel", "Fontaine", "Gupta", "Holt", "Iyer", "Joshi", "Khan", "Lund", "Moreno",
]
PEOPLE_A_COMPANY = 16  # the most contacts one company has; a place past it would borrow the next company's names
INTERNAL = [
    "CFO",
    "General Counsel",
    "Controller",
    "VP Finance",
    "Chief Accounting Officer",
    "CEO",
    "Chair, Audit Committee",
    "Treasurer",
    "VP Procurement",
    "Director of Internal Audit",
    "Finance Manager",
    "Chief Information Officer",
    "Head of Compliance",
]
EXTERNAL = ["Outside counsel", "Technology partner", "Independent consultant"]
STATUS = {"current": "Current", "former": "Former", "new": "New"}
STATUS_VARIANTS = {
    "current": ["Current Client", "Existing", "Client - Tax", "ACTIVE CLIENT", "Tax client", "Y", "yes"],
    "former": ["Past Client", "Ex-Client", "Alumni", "prior client", "Former"],
    "new": ["Prospect", "Non-client", "n/a", "New", "none"],
}


def add_days(iso: str, days: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


def slug(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())[:28] or "company"


@dataclass
class Person:
    name: str
    role: str
    email: str
    visible: bool = True
    stale: bool = False
    left_date: str = ""
    influential: bool = False


@dataclass
class Company:
    account_id: str
    name: str
    domain: str
    tier: str
    relationship: str
    industry: str
    journey: str
    outcome: str
    story: str = ""
    progressed: bool = False
    on_list: bool = True
    people: list = field(default_factory=list)
    opp_id: str = ""
    opp_name: str = "AI assurance review"
    fee: int = 340000
    contract: str = "Engagement letter"
    progression_date: str = ""
    signature_date: str = ""
    webinar: bool = False
    linkedin: bool = False
    pre_download: bool = False
    post_download: bool = False
    direct_mail: bool = False
    reached: str = ""
    expect: dict = field(default_factory=dict)
    revenue: int | None = None
    employees: int | None = None
    geography: str = ""
    tech_budget: int | None = None
    size: str = ""

    def __post_init__(self) -> None:
        if not self.opp_id:
            self.opp_id = f"{self.account_id}-1"


class Book:
    def __init__(self) -> None:
        self.tables = {name: [] for name in FILES}
        self.seen = set()
        self.seq = 0
        self.notes_truth = []
        self.expected = []

    def _id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}-{self.seq:05d}"

    def add(self, filename: str, row: dict) -> None:
        # Check type and status stay in the key. Acceptance and conflict often
        # open on the same day, and collapsing them hid the real open date.
        kind = (
            row.get("signal")
            or row.get("event_type")
            or row.get("activity_type")
            or row.get("event")
            or row.get("signal_hint")
            or row.get("check_type")
            or row.get("content_type")
            or row.get("context_type")
        )
        detail = (row.get("body") or row.get("detail") or row.get("headline") or "")[:80]
        key = (
            filename,
            row.get("company_name"),
            row.get("occurred_at"),
            kind,
            row.get("status") or "",
            row.get("person_name"),
            row.get("opportunity_id"),
            detail,
        )
        if key in self.seen:
            return
        self.seen.add(key)
        row = {k: v for k, v in row.items() if not k.startswith("_")}
        self.tables[filename].append(row)


def own_name(account_id: str, index: int) -> str:
    """The name of the person in this place at this company: a different one for every company and place."""
    if index >= PEOPLE_A_COMPANY:
        raise ValueError(f"{account_id} has more than {PEOPLE_A_COMPANY} contacts; raise PEOPLE_A_COMPANY and check the lists are long enough.")
    kind, number = account_id.split("-")  # ACC-001 to ACC-120 are on the list; OFF-X1 to OFF-X3 are not
    place = (int(number.lstrip("X")) + (120 if kind == "OFF" else 0)) * PEOPLE_A_COMPANY + index
    if place >= len(FIRST) * len(LAST):
        raise ValueError("The name lists are too short for this many companies.")
    return f"{FIRST[place % len(FIRST)]} {LAST[place % len(LAST)]}"


def person_for(co: Company, role: str, visible: bool = True, name: str | None = None, stale: bool = False, left_date: str = "") -> Person:
    for existing in co.people:
        if existing.role == role and (name is None or existing.name == name):
            return existing
    index = len(co.people)
    if name:
        full = name
    else:
        full = own_name(co.account_id, index)
    email_name = full.lower().replace(" ", ".").replace(",", "")
    created = Person(
        name=full,
        role=role,
        email=f"{email_name}@{co.domain}",
        visible=visible,
        stale=stale,
        left_date=left_date,
        influential=role in {"General Counsel", "Chair, Audit Committee", "CFO"} or role in EXTERNAL,
    )
    co.people.append(created)
    return created


def cfo(co: Company) -> Person:
    return person_for(co, "CFO")


def emit_email(book: Book, co: Company, when: str, event: str, who: Person | None = None, program: str = "email_outreach", bot: bool = False, opp: str = "") -> None:
    who = who or cfo(co)
    book.add(
        "email_events.csv",
        {
            "event_id": book._id("EM"),
            "company_name": co.name,
            "email": who.email,
            "person_name": who.name,
            "event_type": event,
            "occurred_at": when,
            "received_at": when,
            "program_id": program,
            "is_bot": "1" if bot else "0",
            "user_agent": "MailApp/1.0" if bot else "Outlook",
            "opportunity_id": opp,
            "_fuzzy": "",
        },
    )


def emit_web(book: Book, co: Company, when: str, program: str = "website", referrer: str = "https://www.google.com/", page: str = "/ai-assurance") -> None:
    book.add(
        "web_visits.csv",
        {
            "visit_id": book._id("WEB"),
            "company_name": co.name,
            "domain": co.domain,
            "occurred_at": when,
            "received_at": when,
            "program_id": program,
            "referrer": referrer,
            "page": page,
        },
    )


def emit_event(book: Book, co: Company, when: str, kind: str, program: str, who: Person | None = None, fuzzy: str = "", opp: str = "", label: str = "") -> None:
    who = who or cfo(co)
    book.add(
        "event_attendance.csv",
        {
            "event_id": book._id("EV"),
            "company_name": fuzzy or co.name,
            "person_name": who.name,
            "role": who.role,
            "event_name": label or kind,
            "event_kind": kind,
            "occurred_at": when,
            "received_at": when,
            "program_id": program,
            "opportunity_id": opp or co.opp_id,
            "_fuzzy": fuzzy,
            "_canonical": co.name,
        },
    )


def emit_activity(book: Book, co: Company, when: str, kind: str, who: Person, opp: str, subject: str, fuzzy: str = "") -> None:
    book.add(
        "crm_activities.csv",
        {
            "activity_id": book._id("ACT"),
            "company_name": fuzzy or co.name,
            "person_name": who.name,
            "role": who.role,
            "activity_type": kind,
            "occurred_at": when,
            "received_at": when,
            "program_id": "",
            "opportunity_id": opp,
            "subject": subject,
            "_fuzzy": fuzzy,
            "_canonical": co.name,
        },
    )
    if kind in {"meeting_decider", "discovery_meeting", "inbound_inquiry"} and not fuzzy:
        stage = {
            "meeting_decider": "Qualified Lead",
            "inbound_inquiry": "Qualified Lead",
            "discovery_meeting": "Active Conversation",
        }[kind]
        if not co.progression_date and stage == "Qualified Lead":
            co.progression_date = when
        if kind == "discovery_meeting" and co.reached != "proposal":
            co.reached = "qualified"
        emit_crm(book, co, when, stage, opp, "crm_claim", "")


def emit_crm(book: Book, co: Company, when: str, stage: str, opp: str, hint: str, loss_reason: str, name: str | None = None, fee: int | None = None, contract: str | None = None) -> None:
    book.add(
        "crm_opportunities.csv",
        {
            "opportunity_id": opp,
            "company_name": co.name,
            "opportunity_name": name or co.opp_name,
            "crm_stage": stage,
            "occurred_at": when,
            "received_at": when,
            "fee": str(co.fee if fee is None else fee),
            "outcome": "signed" if hint == "signed" else ("lost" if hint.startswith("lost") else ""),
            "loss_reason": loss_reason,
            "contract_type": contract or co.contract,
            "practice": "AI Assurance",
            "signal_hint": hint,
        },
    )


def emit_proposal(book: Book, co: Company, when: str, event: str, opp: str, detail: str = "", fee: int | None = None, contract: str | None = None) -> None:
    book.add(
        "proposals.csv",
        {
            "proposal_id": book._id("PR"),
            "company_name": co.name,
            "opportunity_id": opp,
            "occurred_at": when,
            "received_at": when,
            "fee": str(co.fee if fee is None else fee),
            "contract_type": contract or co.contract,
            "event": event,
            "detail": detail,
        },
    )
    if event == "sent":
        co.reached = "proposal"
        emit_crm(book, co, when, "Proposal / RFP", opp, "crm_claim", "", fee=fee, contract=contract)


def emit_check(book: Book, co: Company, when: str, check_type: str, status: str, opp: str, detail: str) -> None:
    book.add(
        "firm_checks.csv",
        {
            "check_id": book._id("CK"),
            "company_name": co.name,
            "opportunity_id": opp,
            "check_type": check_type,
            "status": status,
            "occurred_at": when,
            "received_at": when,
            "detail": detail,
        },
    )


def emit_verbal(book: Book, co: Company, when: str, who: Person, opp: str) -> None:
    """A verbal yes in a note and in the activity file, so the stage is not notes-only."""
    emit_note(book, co, when, "They said yes.", who, opp, "known", "verbal_yes")
    emit_activity(book, co, when, "verbal_yes", who, opp, "Verbal yes recorded in the activity log.")
    emit_crm(book, co, when, "Verbal Commitment", opp, "crm_claim", "", fee=co.fee, contract=co.contract, name=co.opp_name)


def emit_note(book: Book, co: Company, when: str, body: str, who: Person, opp: str, note_class: str, signal: str = "") -> None:
    note_id = book._id("NOTE")
    book.add(
        "notes.csv",
        {
            "note_id": note_id,
            "company_name": co.name,
            "person_name": who.name,
            "role": who.role,
            "occurred_at": when,
            "received_at": when,
            "body": body,
            "author": "Engagement partner",
            "opportunity_id": opp,
            "note_class": note_class,
        },
    )
    if note_class in {"known", "hedge", "paraphrase"}:
        book.notes_truth.append({"note_id": note_id, "category": note_class, "signal": signal, "account_name": co.name})


def emit_referral(book: Book, co: Company, when: str, kind: str, program: str, opp: str) -> None:
    book.add(
        "referrals.csv",
        {
            "referral_id": book._id("REF"),
            "company_name": co.name,
            "partner_name": "Northwind Technology Partners" if "technology" in program else "A Calder Hollis partner",
            "referral_type": kind,
            "occurred_at": when,
            "received_at": when,
            "program_id": program,
            "opportunity_id": opp,
            "notes": "",
        },
    )
    if not co.progression_date:
        co.progression_date = when
    emit_crm(book, co, when, "Qualified Lead", opp, "crm_claim", "")


def emit_billing(book: Book, co: Company, when: str, amount: int, service: str) -> None:
    book.add(
        "billing.csv",
        {
            "invoice_id": book._id("INV"),
            "company_name": co.name,
            "occurred_at": when,
            "received_at": when,
            "amount": str(amount),
            "service": service,
        },
    )


def emit_ad(book: Book, co: Company, when: str, event: str = "impression") -> None:
    book.add(
        "ad_events.csv",
        {
            "ad_id": book._id("AD"),
            "company_name": co.name,
            "domain": co.domain,
            "event_type": event,
            "occurred_at": when,
            "received_at": when,
            "program_id": "linkedin_ads",
        },
    )


def emit_content(book: Book, co: Company, when: str, kind: str, program: str, title: str, who: Person | None = None) -> None:
    who = who or cfo(co)
    book.add(
        "content_events.csv",
        {
            "content_id": book._id("CT"),
            "company_name": co.name,
            "person_name": who.name,
            "email": who.email,
            "content_type": kind,
            "title": title,
            "occurred_at": when,
            "received_at": when,
            "program_id": program,
            "opportunity_id": co.opp_id,
        },
    )


def emit_context(book: Book, co: Company, when: str, kind: str, headline: str) -> None:
    book.add(
        "market_context.csv",
        {
            "context_id": book._id("MX"),
            "company_name": co.name,
            "context_type": kind,
            "occurred_at": when,
            "received_at": when,
            "headline": headline,
        },
    )


def standard_checks(book: Book, co: Company, when: str, opp: str, acceptance="cleared", conflict="cleared", independence="auto") -> None:
    emit_check(book, co, when, "acceptance", "opened", opp, "Acceptance opened.")
    if acceptance == "cleared":
        emit_check(book, co, add_days(when, 4), "acceptance", "cleared", opp, "Acceptance cleared.")
    elif acceptance == "held":
        emit_check(book, co, add_days(when, 4), "acceptance", "held", opp, "Acceptance is still open.")
    emit_check(book, co, when, "conflict", "opened", opp, "Conflict check opened.")
    if conflict == "cleared":
        emit_check(book, co, add_days(when, 5), "conflict", "cleared", opp, "Conflict check cleared.")
    elif conflict == "open":
        emit_check(book, co, add_days(when, 5), "conflict", "open", opp, "The conflict check is still open.")
    if independence == "auto":
        independence = "cleared" if co.relationship == "current" else ""
    if independence:
        emit_check(book, co, when, "independence", "opened", opp, "Independence check opened.")
        if independence == "cleared":
            emit_check(book, co, add_days(when, 6), "independence", "cleared", opp, "Independence cleared.")
        elif independence == "blocked":
            emit_check(book, co, add_days(when, 10), "independence", "blocked", opp, "Audit client. Advisory work is off limits.")


def maybe_quote(book: Book, co: Company, when: str, opp: str, received: bool = True) -> None:
    if co.fee <= 250000:
        return
    emit_proposal(book, co, when, "second_quote_required", opp, "A second quote is required above $250,000.")
    if received:
        emit_proposal(book, co, add_days(when, 12), "second_quote_received", opp, "The second quote is in.")


def keep_warm(book: Book, co: Company, start: str, terminal: str, who: Person, opp: str, closed: bool, staff: bool = False) -> None:
    for review in REVIEWS:
        if review <= start:
            continue
        if closed and review >= terminal:
            continue
        meet = add_days(review, -12)
        if meet <= start:
            continue
        if closed and meet >= terminal:
            continue
        kind = "meeting_staff" if staff else "meeting_decider"
        emit_activity(book, co, meet, kind, who, opp, "Working session.")


def need_note(book: Book, co: Company, when: str, who: Person, opp: str) -> None:
    emit_note(book, co, when, "They need an AI controls review.", who, opp, "known", "need_confirmed")


def lose(book: Book, co: Company, when: str, opp: str, reason: str, hint: str = "lost") -> None:
    stage = "Lost"
    emit_crm(book, co, when, stage, opp, hint, reason)


def sign(book: Book, co: Company, when: str, opp: str, fee: int | None = None, contract: str | None = None, name: str | None = None) -> None:
    co.signature_date = when
    emit_crm(book, co, when, "Signed Agreement", opp, "signed", "", name=name, fee=fee, contract=contract)


def build_roster(cfg: dict) -> list[Company]:
    specials = [
        _co("ACC-001", "ABC Corp", "marketing", "open_proposal", "new", "Strategic", "Manufacturing", "abc", True),
        _co("ACC-002", "Ivenbrook Energy", "marketing", "open_verbal", "new", "Strategic", "Energy", "ivenbrook", True),
        _co("ACC-003", "Alcott Insurance", "marketing", "lost_proposal", "new", "Priority", "Insurance", "alcott", True),
        _co("ACC-004", "Pellam Industries", "marketing", "lost_early", "current", "Strategic", "Manufacturing", "pellam", True),
        _co("ACC-005", "Hart & Voss Logistics", "marketing", "open_discovery", "new", "Priority", "Logistics", "hart", True),
        _co("ACC-006", "Sable Harbor Bank", "marketing", "open_verbal", "new", "Strategic", "Banking", "sable", True),
        _co("ACC-007", "Quarry Health System", "marketing", "open_verbal", "new", "Strategic", "Health", "quarry", True),
        _co("ACC-008", "Redcedar Municipal", "marketing", "lost_proposal", "new", "Priority", "Municipal", "redcedar", True),
        _co("ACC-009", "Brightspan Utilities", "tech_referral", "signed", "new", "Strategic", "Utilities", "brightspan", True),
        _co("ACC-010", "Marrow Street Holdings", "marketing", "open_verbal", "current", "Priority", "Holdings", "marrow", True),
        _co("ACC-011", "Oldwick Mutual", "none", "target", "former", "Watch", "Insurance", "oldwick", False),
        _co("ACC-012", "Vesper Analytics", "marketing", "aware", "new", "Watch", "Software", "vesper", False),
        _co("ACC-013", "Drumlin Foods", "marketing", "stalled", "new", "Priority", "Foods", "drumlin", True),
        _co("ACC-014", "Keswick Retail Group", "marketing", "stalled", "new", "Priority", "Retail", "keswick", True),
        _co("ACC-015", "Hollisby Transit", "marketing", "lost_early", "new", "Priority", "Transit", "hollisby", True),
        _co("ACC-016", "Yarrow Chemicals", "marketing", "stalled", "new", "Watch", "Chemicals", "yarrow", True),
        _co("ACC-017", "Bramble Payments", "marketing", "interested", "new", "Priority", "Payments", "bramble", False),
        _co("ACC-018", "Cinder Peak Mining", "marketing", "interested", "new", "Watch", "Mining", "cinder", False),
        _co("ACC-019", "Lowland Textiles", "marketing", "aware", "new", "Watch", "Textiles", "lowland", False),
        _co("ACC-020", "Ostler Packaging", "marketing", "stalled", "new", "Priority", "Packaging", "ostler", True),
        _co("ACC-021", "Nimblepath Software", "marketing", "open_qualified", "new", "Priority", "Software", "nimblepath", True),
        _co("ACC-022", "Greycote Mutual", "none", "target", "new", "Watch", "Insurance", "greycote", False),
        _co("ACC-031", "Latefile Industries", "roundtable", "signed", "new", "Priority", "Manufacturing", "latefile", True),
        _co("ACC-032", "Botopen Retail", "none", "target", "new", "Watch", "Retail", "botopen", False),
        _co("ACC-033", "Plover Remarks", "marketing", "interested", "new", "Watch", "Media", "plover", False),
        _co("ACC-034", "Reasonless Logistics", "marketing", "lost_proposal", "new", "Priority", "Logistics", "reasonless", True),
        _co("ACC-036", "Umber Transit Authority", "marketing", "lost_proposal", "new", "Priority", "Transit", "umber", True),
        _co("ACC-040", "Elm & Darrow", "conference", "signed", "current", "Strategic", "Professional", "elm", True),
        _co("ACC-041", "Exposure Only Metals", "marketing", "aware", "new", "Watch", "Metals", "exposure", False),
        _co("ACC-116", "Fenwick Goods", "marketing", "interested", "new", "Priority", "Consumer", "fenwick", False),
    ]
    companies = list(specials)
    used_names = {co.name for co in companies}
    used_ids = {co.account_id for co in companies}
    fillers = _filler_plan()
    name_pool = _names(used_names)
    next_num = 1
    for journey, outcome in fillers:
        while True:
            account_id = f"ACC-{next_num:03d}"
            next_num += 1
            if account_id not in used_ids:
                used_ids.add(account_id)
                break
        name = name_pool.pop(0)
        progressed = outcome in {"signed", "lost_proposal", "lost_early", "never", "open_proposal", "open_verbal", "open_discovery", "open_qualified", "stalled"}
        companies.append(
            _co(account_id, name, journey, outcome, "", "", "Industrial", "", progressed)
        )
    _assign_relationship_and_tier(companies)
    for co in companies:
        co.domain = f"{slug(co.name)}.example"
        if not co.fee:
            co.fee = 340000
    _assign_marketing_flags(companies)
    on_list = [co for co in companies if co.on_list]
    assert len(on_list) == 120
    assert sum(1 for co in on_list if co.tier == "Strategic") == 25
    assert sum(1 for co in on_list if co.tier == "Priority") == 45
    assert sum(1 for co in on_list if co.tier == "Watch") == 50
    assert sum(1 for co in on_list if co.relationship == "current") == 30
    assert sum(1 for co in on_list if co.relationship == "former") == 10
    assert sum(1 for co in on_list if co.relationship == "new") == 80
    journeys = {}
    for co in on_list:
        journeys[co.journey] = journeys.get(co.journey, 0) + 1
    assert journeys == {
        "roundtable": 22,
        "tech_referral": 14,
        "partner_intro": 10,
        "rfp_led": 4,
        "conference": 16,
        "marketing": 34,
        "none": 20,
    }, journeys
    off = [
        _co("OFF-X1", "Lantern & Coe", "conference", "signed", "off_list", "Off-list", "Manufacturing", "lantern", True, on_list=False),
        _co("OFF-X2", "Barrow Kiln Studios", "partner_intro", "interested", "off_list", "Off-list", "Consumer", "barrow", False, on_list=False),
        _co("OFF-X3", "Nash & Pinion", "conference", "interested", "off_list", "Off-list", "Industrial", "nash", False, on_list=False),
    ]
    for co in off:
        co.domain = f"{slug(co.name)}.example"
    for co in off:
        for other in on_list:
            assert name_score(co.name, other.name) < 0.93, (co.name, other.name)
    return companies + off


def _co(account_id, name, journey, outcome, rel, tier, industry, story, progressed, on_list=True) -> Company:
    return Company(
        account_id=account_id,
        name=name,
        domain="",
        tier=tier,
        relationship=rel,
        industry=industry,
        journey=journey,
        outcome=outcome,
        story=story,
        progressed=progressed,
        on_list=on_list,
        fee=360000 if story == "abc" else 340000,
    )


def _filler_plan() -> list[tuple[str, str]]:
    plan = []
    # Two more roundtable companies move forward, and one more signs, so the
    # roundtable gap clears 25 points on both comparisons.
    plan += [("roundtable", outcome) for outcome in ["signed"] * 9 + ["lost_proposal"] * 2 + ["open_proposal"] + ["open_verbal"] * 2 + ["open_discovery"] * 3 + ["open_qualified"] * 2 + ["interested"] * 2]
    plan += [("tech_referral", outcome) for outcome in ["signed"] * 4 + ["lost_proposal"] * 2 + ["never"] * 2 + ["open_proposal"] * 3 + ["open_verbal"] * 2]
    plan += [("partner_intro", outcome) for outcome in ["signed"] + ["lost_proposal"] * 2 + ["open_qualified"] * 2 + ["interested"] * 5]
    plan += [("rfp_led", outcome) for outcome in ["signed", "lost_proposal", "lost_proposal", "open_proposal"]]
    plan += [("conference", outcome) for outcome in ["signed"] * 2 + ["lost_proposal"] * 2 + ["open_discovery"] * 2 + ["interested"] * 9]
    plan += [("marketing", outcome) for outcome in ["lost_proposal"] * 2 + ["interested"] * 8]
    plan += [("none", "aware")] * 17
    assert len(plan) == 90, len(plan)
    return plan


def _names(used: set[str]) -> list[str]:
    first = ["North", "South", "Silver", "Golden", "Blue", "Red", "Oak", "River", "Stone", "High", "Clear", "Fair"]
    second = ["Harbor Mills", "Field Systems", "Peak Health", "Line Bank", "Road Logistics", "Bay Energy", "Park Foods", "Gate Retail", "Hill Mining", "Wood Holdings", "Shore Software", "Glen Clinics"]
    names = []
    for left in first:
        for right in second:
            candidate = f"{left} {right}"
            if candidate not in used:
                names.append(candidate)
    assert len(names) >= 90
    return names


def _assign_relationship_and_tier(companies: list[Company]) -> None:
    for co in companies:
        if co.journey == "tech_referral" and not co.relationship:
            co.relationship = "new"
    progress_pool = [co for co in companies if co.on_list and co.progressed and not co.relationship and co.journey != "tech_referral"]
    quiet_pool = [co for co in companies if co.on_list and not co.progressed and not co.relationship]
    current_progress = sum(1 for co in companies if co.relationship == "current" and co.progressed)
    need_current_progress = 27 - current_progress
    for co in progress_pool[:need_current_progress]:
        co.relationship = "current"
    current_quiet = sum(1 for co in companies if co.relationship == "current" and not co.progressed)
    for co in quiet_pool:
        if current_quiet >= 3:
            break
        if not co.relationship:
            co.relationship = "current"
            current_quiet += 1
    former = sum(1 for co in companies if co.relationship == "former")
    for co in companies:
        if former >= 10:
            break
        if co.on_list and not co.relationship and not co.progressed:
            co.relationship = "former"
            former += 1
    for co in companies:
        if co.on_list and not co.relationship:
            co.relationship = "new"
    need = {"Strategic": 25, "Priority": 45, "Watch": 50}
    for co in companies:
        if co.tier in need:
            need[co.tier] -= 1
    for co in companies:
        if co.tier or not co.on_list:
            continue
        for label in ("Strategic", "Priority", "Watch"):
            if need[label] > 0:
                co.tier = label
                need[label] -= 1
                break


def _assign_marketing_flags(companies: list[Company]) -> None:
    current_p = [co for co in companies if co.on_list and co.relationship == "current" and co.progressed]
    current_n = [co for co in companies if co.on_list and co.relationship == "current" and not co.progressed]
    for index, co in enumerate(current_p):
        co.webinar = index < max(len(current_p) - 5, 0)
    for index, co in enumerate(current_n):
        co.webinar = index < max(len(current_n) - 1, 0)
    others = [co for co in companies if co.on_list and co.relationship != "current" and co.outcome != "target"]
    for index, co in enumerate(others):
        co.webinar = index % 7 == 0
    progressors = [co for co in companies if co.on_list and co.progressed]
    quiet = [co for co in companies if co.on_list and not co.progressed and co.outcome != "target"]
    for index, co in enumerate(progressors):
        co.linkedin = index % 2 == 0
        co.post_download = index < 45
        co.pre_download = index < 10
    for index, co in enumerate(quiet):
        co.linkedin = index % 2 == 0
        if index < 8:
            co.pre_download = True
    awareish = [co for co in companies if co.on_list and co.outcome != "target"]
    for co in awareish[:4]:
        co.direct_mail = True
    # These stories must stay at Aware or Target. A download would look like interest.
    for co in companies:
        if co.story in {"vesper", "lowland", "exposure", "botopen", "oldwick", "greycote"}:
            co.pre_download = False
            co.post_download = False
            co.webinar = False


def _assign_profiles(companies: list[Company]) -> None:
    """Synthetic profile facts. A few are blank on purpose. None of this is inferred later."""
    for co in companies:
        if not co.on_list:
            continue
        number = int(co.account_id.split("-")[1])
        co.revenue = 250_000_000 + (number * 53_000_000) % 1_800_000_000
        co.employees = 600 + (number * 97) % 12000
        co.geography = "Canada" if number % 11 == 0 else "United States"
        co.tech_budget = 1_500_000 + (number * 180_000) % 12_000_000
        co.size = "Large" if co.employees >= 2000 else "Medium" if co.employees >= 500 else "Small"
    named = {co.story: co for co in companies}
    bramble = named.get("bramble")
    if bramble:
        # Small, outside the written profile, and still a live pursuit.
        bramble.revenue = 12_000_000
        bramble.employees = 80
        bramble.geography = "United Kingdom"
        bramble.tech_budget = 150_000
        bramble.size = "Small"
    vesper = named.get("vesper")
    if vesper:
        vesper.revenue = None
        vesper.employees = None
        vesper.size = ""
    oldwick = named.get("oldwick")
    if oldwick:
        oldwick.tech_budget = None
        oldwick.geography = ""


def generate() -> None:
    cfg = load_all()
    companies = build_roster(cfg)
    _assign_profiles(companies)
    book = Book()
    # Each listed company has one owner at the firm: the account leaders in config/roles.yaml, in turn.
    leaders = [user["name"] for user in cfg["roles"]["users"] if user["role"] == "account_leader"]
    for co in companies:
        if co.on_list:
            book.add(
                "target_accounts.csv",
                {
                    "account_id": co.account_id,
                    "company_name": co.name,
                    "website_domain": co.domain,
                    "tier": co.tier,
                    "client_status": STATUS[co.relationship],
                    "industry": co.industry,
                    "annual_revenue": "" if co.revenue is None else co.revenue,
                    "employee_count": "" if co.employees is None else co.employees,
                    "geography": co.geography,
                    "tech_budget": "" if co.tech_budget is None else co.tech_budget,
                    "company_size": co.size,
                    "account_owner": leaders[int(co.account_id.split("-")[1]) % len(leaders)] if leaders else "",
                },
            )
        _emit_company(book, co)
    _second_pass(book, companies)
    _billing_and_contacts(book, companies)
    _client_replies(book, companies)
    _write(book, companies, cfg)
    print(f"Wrote synthetic data for {len(companies)} companies.")


def _emit_company(book: Book, co: Company) -> None:
    if co.story:
        STORIES[co.story](book, co)
        return
    if not co.on_list:
        return
    _emit_filler(book, co)


def _emit_filler(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    index = int(co.account_id.split("-")[1])
    if co.outcome == "target":
        return
    if co.outcome == "aware" or co.journey == "none":
        emit_email(book, co, "2024-12-24", "sent", who)
        emit_email(book, co, "2024-12-30", "open", who)
        return
    if co.journey == "tech_referral":
        _emit_tech(book, co, index, who, opp)
        return
    if co.journey == "rfp_led":
        _emit_rfp(book, co, index, who, opp)
        return
    start = date(2024, 12, 13) + timedelta(days=(index * 11) % 180)
    start_s = start.isoformat()
    if co.journey == "roundtable":
        emit_email(book, co, add_days(start_s, -14), "sent", who)
        emit_event(book, co, start_s, "roundtable", "executive_roundtables", who, label="Executive roundtable")
        if co.outcome == "interested":
            return
        _pipeline_after(book, co, add_days(start_s, 36), who, opp, index)
        return
    if co.journey == "conference":
        emit_event(book, co, start_s, "conference", "industry_conferences", who, label="Industry conference")
        if co.outcome == "interested":
            return
        _pipeline_after(book, co, add_days(start_s, 40), who, opp, index)
        return
    if co.journey == "partner_intro":
        emit_referral(book, co, start_s, "partner_intro", "partner_introductions", opp)
        if co.outcome == "interested":
            return
        _pipeline_after(book, co, add_days(start_s, 30), who, opp, index, already_qualified=True)
        return
    emit_email(book, co, start_s, "sent", who)
    emit_email(book, co, add_days(start_s, 10), "click", who)
    if co.outcome == "interested":
        return
    _pipeline_after(book, co, add_days(start_s, 40), who, opp, index)


def _pipeline_after(book: Book, co: Company, qualified: str, who: Person, opp: str, index: int, already_qualified: bool = False) -> None:
    if not already_qualified:
        emit_activity(book, co, qualified, "meeting_decider", who, opp, "First meeting with the CFO.")
        need_note(book, co, qualified, who, opp)
        co.progression_date = co.progression_date or qualified
    else:
        need_note(book, co, qualified, who, opp)
    if co.outcome in {"open_qualified"}:
        keep_warm(book, co, qualified, "2026-11-11", who, opp, closed=False)
        standard_checks(book, co, add_days(qualified, 20), opp)
        return
    discovery = add_days(qualified, 34)
    emit_activity(book, co, discovery, "discovery_meeting", who, opp, "Discovery meeting.")
    standard_checks(book, co, discovery, opp)
    co.reached = "qualified"
    if co.outcome == "open_discovery":
        keep_warm(book, co, discovery, "2026-11-11", who, opp, closed=False)
        return
    if co.outcome == "lost_early":
        lose(book, co, add_days(discovery, 20), opp, "Changed priorities")
        return
    proposal = add_days(discovery, 36)
    emit_proposal(book, co, proposal, "sent", opp, "Proposal sent.")
    maybe_quote(book, co, proposal, opp, received=True)
    co.reached = "proposal"
    if co.outcome == "open_proposal":
        keep_warm(book, co, proposal, "2026-11-11", who, opp, closed=False)
        return
    if co.outcome == "lost_proposal":
        lose(book, co, add_days(proposal, 30), opp, "Lost after the proposal.")
        return
    verbal = add_days(proposal, 28)
    emit_verbal(book, co, verbal, who, opp)
    if co.outcome == "open_verbal":
        keep_warm(book, co, verbal, "2026-11-11", who, opp, closed=False)
        return
    signed = add_days(verbal, 24)
    sign(book, co, signed, opp)
    keep_warm(book, co, qualified, signed, who, opp, closed=True)


def _emit_tech(book: Book, co: Company, index: int, who: Person, opp: str) -> None:
    start = (date(2024, 12, 20) + timedelta(days=(index % 9) * 21)).isoformat()
    emit_referral(book, co, start, "technology_partner", "technology_partner_referrals", opp)
    co.contract = "Master agreement and statement of work"
    if co.outcome == "never":
        emit_note(book, co, add_days(start, 18), "They declined.", who, opp, "known", "negative_reply")
        lose(book, co, add_days(start, 24), opp, "Declined after the referral.")
        return
    discovery = add_days(start, 40)
    emit_activity(book, co, discovery, "discovery_meeting", who, opp, "Discovery after the referral.")
    standard_checks(book, co, discovery, opp)
    need_note(book, co, discovery, who, opp)
    proposal = add_days(start, 100)
    emit_proposal(book, co, proposal, "sent", opp, "Proposal sent.")
    maybe_quote(book, co, proposal, opp, True)
    co.reached = "proposal"
    if co.outcome == "lost_proposal":
        lose(book, co, add_days(proposal, 28), opp, "Lost after the proposal.")
        return
    if co.outcome == "open_proposal":
        keep_warm(book, co, proposal, "2026-11-11", who, opp, False)
        return
    verbal = add_days(start, 160)
    emit_verbal(book, co, verbal, who, opp)
    if co.outcome == "open_verbal":
        keep_warm(book, co, verbal, "2026-11-11", who, opp, False)
        return
    signed = add_days(start, 210)
    sign(book, co, signed, opp)
    months = (date.fromisoformat(signed) - date.fromisoformat(start)).days / 30.437
    assert 6.7 <= months <= 7.3, months
    keep_warm(book, co, discovery, signed, who, opp, True)


def _emit_rfp(book: Book, co: Company, index: int, who: Person, opp: str) -> None:
    start = (date(2025, 3, 15) + timedelta(days=index % 40)).isoformat()
    emit_email(book, co, add_days(start, -20), "sent", who)
    emit_note(book, co, start, "A formal RFP was issued.", who, opp, "known", "rfp_received")
    emit_crm(book, co, start, "Proposal / RFP", opp, "crm_claim", "")
    co.reached = "proposal"
    co.progression_date = start
    standard_checks(book, co, start, opp)
    maybe_quote(book, co, start, opp, True)
    if co.outcome == "lost_proposal":
        lose(book, co, add_days(start, 40), opp, "Lost after the RFP.")
        return
    if co.outcome == "open_proposal":
        keep_warm(book, co, start, "2026-11-11", who, opp, False)
        return
    sign(book, co, add_days(start, 80), opp)


def STORIES_abc(book: Book, co: Company) -> None:
    gc = person_for(co, "General Counsel", visible=False, name="Jordan Hale")
    finance = person_for(co, "CFO", visible=True, name="Elena Voss")
    opp = co.opp_id
    co.fee = 360000
    emit_email(book, co, "2024-12-17", "sent", finance)
    emit_email(book, co, "2025-01-01", "open", finance)
    emit_email(book, co, "2025-02-27", "click", finance)
    emit_web(book, co, "2025-04-15")
    emit_activity(book, co, "2025-07-30", "meeting_decider", finance, opp, "Meeting with the CFO.")
    emit_note(book, co, "2025-07-30", "They need an AI controls review before the year is out.", finance, opp, "known", "need_confirmed")
    co.progression_date = "2025-07-30"
    emit_activity(book, co, "2025-10-21", "discovery_meeting", finance, opp, "Discovery meeting.")
    standard_checks(book, co, "2025-10-24", opp)
    for when in ("2025-11-26", "2026-01-01", "2026-02-02", "2026-03-16", "2026-04-21"):
        emit_activity(book, co, when, "meeting_decider", finance, opp, "Follow-up with finance.")
    emit_note(book, co, "2026-04-21", "The budget is approved.", finance, opp, "known", "budget_confirmed")
    emit_note(book, co, "2026-04-21", "They want to decide by November 2026.", finance, opp, "known", "timeline_confirmed")
    emit_proposal(book, co, "2026-06-01", "sent", opp, "Proposal sent to ABC Corp.")
    maybe_quote(book, co, "2026-06-01", opp, received=False)
    emit_proposal(book, co, "2026-09-23", "second_quote_received", opp, "The second quote is in.")
    emit_activity(book, co, "2026-07-09", "meeting_decider", finance, opp, "Proposal questions.")
    emit_activity(book, co, "2026-08-19", "meeting_decider", finance, opp, "Scope review.")
    emit_activity(book, co, "2026-10-20", "meeting_decider", gc, opp, "Legal review of the terms.")
    emit_note(book, co, "2026-10-20", "The general counsel is reviewing the terms.", gc, opp, "known", "legal_review")
    co.reached = "proposal"
    book.expected += [
        {"account_name": co.name, "review_date": "2026-11-11", "stage": "Proposal / RFP", "trend": "Progressing", "confidence": "High", "attention": "Act now", "action_id": "A5"},
    ]


def STORIES_ivenbrook(book: Book, co: Company) -> None:
    who = person_for(co, "CFO", name="Marcus Ellery")
    opp = co.opp_id
    emit_email(book, co, "2025-07-14", "click", who)
    emit_activity(book, co, "2025-11-19", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-11-19"
    need_note(book, co, "2025-11-19", who, opp)
    emit_activity(book, co, "2025-12-30", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-12-30", opp)
    for when in ("2026-01-31", "2026-03-16", "2026-04-26", "2026-07-20", "2026-08-31", "2026-10-06"):
        emit_activity(book, co, when, "meeting_decider", who, opp, "Pursuit meeting.")
    emit_proposal(book, co, "2026-06-09", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2026-06-09", opp, True)
    emit_verbal(book, co, "2026-10-17", who, opp)
    emit_note(book, co, "2026-11-02", "Procurement is delaying the decision.", who, opp, "known", "procurement_delay")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Verbal Commitment", "trend": "Slowing", "confidence": "Medium", "attention": "Act now", "action_id": "A6"})


def STORIES_alcott(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2025-03-03", "click", who)
    emit_activity(book, co, "2025-04-01", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-04-01"
    need_note(book, co, "2025-04-01", who, opp)
    emit_activity(book, co, "2025-05-01", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-05-01", opp)
    emit_activity(book, co, "2025-06-13", "meeting_decider", who, opp, "Follow-up.")
    emit_proposal(book, co, "2025-07-24", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2025-07-24", opp, True)
    emit_activity(book, co, "2025-09-02", "meeting_decider", who, opp, "Proposal review.")
    emit_note(book, co, "2025-10-09", "They said yes.", who, opp, "known", "verbal_yes")
    emit_note(book, co, "2025-10-24", "The budget is frozen.", who, opp, "known", "budget_freeze")
    lose(book, co, "2025-11-28", opp, "Changed priorities after a budget freeze.")
    book.expected += [
        {"account_name": co.name, "review_date": "2025-11-11", "stage": "Verbal Commitment", "trend": "Slowing", "confidence": "Low", "action_id": "A6"},
        {"account_name": co.name, "review_date": "2026-11-11", "stage": "Lost", "attention": "Reduce spend"},
    ]


def STORIES_pellam(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2025-02-21", "sent", who)
    emit_email(book, co, "2025-04-12", "click", who)
    emit_activity(book, co, "2025-05-27", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-05-27"
    need_note(book, co, "2025-05-27", who, opp)
    emit_activity(book, co, "2025-06-17", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-06-17", opp, independence="blocked")
    emit_note(book, co, "2025-07-01", "Advisory work is off limits for this audit client.", who, opp, "known", "independence_blocked")
    lose(book, co, "2025-07-01", opp, "Independence: advisory work is off limits for an audit client.")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Lost", "action_id": "A3"})


def STORIES_hart(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2026-03-24", "click", who)
    emit_activity(book, co, "2026-05-14", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-05-14"
    need_note(book, co, "2026-05-14", who, opp)
    emit_activity(book, co, "2026-06-25", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-06-25", opp, conflict="open")
    emit_activity(book, co, "2026-08-01", "meeting_decider", who, opp, "Follow-up.")
    emit_activity(book, co, "2026-09-12", "meeting_decider", who, opp, "Follow-up.")
    emit_activity(book, co, "2026-09-29", "meeting_decider", who, opp, "Last meeting before the check stalled the work.")
    emit_note(book, co, "2026-10-27", "The conflict check is still open.", who, opp, "known", "conflict_open")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Active Conversation", "trend": "Slowing", "attention": "Find out", "action_id": "A4"})


def STORIES_sable(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2026-03-26", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-03-26"
    need_note(book, co, "2026-03-26", who, opp)
    emit_activity(book, co, "2026-05-01", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-05-01", opp, acceptance="held")
    emit_proposal(book, co, "2026-07-09", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2026-07-09", opp, True)
    emit_activity(book, co, "2026-08-19", "meeting_decider", who, opp, "Proposal review.")
    emit_verbal(book, co, "2026-10-06", who, opp)
    emit_note(book, co, "2026-10-09", "The acceptance check is still open.", who, opp, "known", "acceptance_held")
    emit_activity(book, co, "2026-10-22", "meeting_decider", who, opp, "Status call.")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Verbal Commitment", "trend": "Slowing", "action_id": "A8"})


def STORIES_quarry(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    co.fee = 380000
    emit_activity(book, co, "2026-02-26", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-02-26"
    need_note(book, co, "2026-02-26", who, opp)
    emit_activity(book, co, "2026-04-03", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-04-03", opp)
    emit_proposal(book, co, "2026-05-14", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2026-05-14", opp, received=False)
    for when in ("2026-06-21", "2026-07-30", "2026-09-08", "2026-10-27"):
        emit_activity(book, co, when, "meeting_decider", who, opp, "Pursuit meeting.")
    emit_verbal(book, co, "2026-09-21", who, opp)
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Verbal Commitment", "trend": "Progressing", "confidence": "High", "attention": "Act now", "action_id": "A7"})


def STORIES_redcedar(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2025-10-01", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-10-01"
    need_note(book, co, "2025-10-01", who, opp)
    emit_activity(book, co, "2025-10-30", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-10-30", opp)
    emit_proposal(book, co, "2025-12-16", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2025-12-16", opp, True)
    emit_proposal(book, co, "2026-01-20", "shortlist", opp, "Shortlisted two firms.")
    emit_proposal(book, co, "2026-03-25", "orals", opp, "Orals held.")
    emit_note(book, co, "2026-03-25", "They lost at orals.", who, opp, "known", "lost_at_orals")
    lose(book, co, "2026-03-25", opp, "Lost at orals.", hint="lost_orals")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Lost"})


def STORIES_brightspan(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    co.contract = "Master agreement and statement of work"
    co.fee = 360000
    start = "2025-02-25"
    emit_referral(book, co, start, "technology_partner", "technology_partner_referrals", opp)
    emit_activity(book, co, "2025-04-01", "discovery_meeting", who, opp, "Discovery after the referral.")
    standard_checks(book, co, "2025-04-01", opp)
    need_note(book, co, "2025-04-01", who, opp)
    emit_note(book, co, "2025-05-01", "A formal RFP was issued.", who, opp, "known", "rfp_received")
    emit_proposal(book, co, "2025-05-27", "sent", opp, "Proposal under the RFP.")
    maybe_quote(book, co, "2025-05-27", opp, True)
    emit_proposal(book, co, "2025-06-17", "shortlist", opp, "Shortlist of two.")
    emit_proposal(book, co, "2025-07-29", "orals", opp, "Orals.")
    emit_verbal(book, co, "2025-08-26", who, opp)
    sign(book, co, "2025-09-29", opp)
    months = (date(2025, 9, 29) - date(2025, 2, 25)).days / 30.437
    assert 6.7 <= months <= 7.3
    keep_warm(book, co, "2025-04-01", "2025-09-29", who, opp, True)
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Signed Agreement", "attention": "Won", "action_id": "A1"})


def STORIES_marrow(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    co.contract = "Engagement letter"
    emit_activity(book, co, "2026-03-03", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-03-03"
    need_note(book, co, "2026-03-03", who, opp)
    emit_activity(book, co, "2026-04-13", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-04-13", opp)
    emit_proposal(book, co, "2026-06-17", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2026-06-17", opp, True)
    emit_activity(book, co, "2026-07-28", "meeting_decider", who, opp, "Proposal review.")
    emit_verbal(book, co, "2026-08-31", who, opp)
    emit_note(book, co, "2026-09-29", "The engagement letter is still with their counsel.", who, opp, "known", "contracting_delay")
    emit_activity(book, co, "2026-10-14", "meeting_decider", who, opp, "Status on the letter.")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Verbal Commitment", "trend": "Slowing", "action_id": "A10"})


def STORIES_oldwick(book: Book, co: Company) -> None:
    person_for(co, "CFO", visible=False, name="Priya Shah", stale=True, left_date="2024-04-26")
    who = co.people[0]
    emit_note(book, co, "2024-12-14", "Our champion left the company.", who, "", "known", "champion_left")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Target", "trend": "Unclear", "attention": "Find out", "action_id": "A11"})


def STORIES_vesper(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_web(book, co, "2025-12-14", referrer="https://chatgpt.com/")
    emit_note(book, co, "2025-12-14", "We found you through an AI assistant.", who, "", "known", "ai_referral_note")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Aware", "action_id": "A19"})


def STORIES_drumlin(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2026-04-21", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-04-21"
    need_note(book, co, "2026-04-21", who, opp)
    emit_activity(book, co, "2026-05-27", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-05-27", opp)
    emit_note(book, co, "2026-06-15", "The budget is frozen.", who, opp, "known", "budget_freeze")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Stalled", "attention": "Reduce spend"})


def STORIES_keswick(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2026-03-24", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-03-24"
    need_note(book, co, "2026-03-24", who, opp)
    emit_activity(book, co, "2026-05-01", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-05-01", opp)
    emit_note(book, co, "2026-06-13", "The CFO left and a new CFO has not started.", who, opp, "known", "leadership_change")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Stalled"})


def STORIES_hollisby(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2025-12-24", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-12-24"
    need_note(book, co, "2025-12-24", who, opp)
    emit_note(book, co, "2026-02-26", "Changed priorities.", who, opp, "known", "changed_priorities")
    lose(book, co, "2026-02-26", opp, "Changed priorities.")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Lost"})


def STORIES_yarrow(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2025-07-13", "click", who)
    emit_activity(book, co, "2025-11-12", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-11-12"
    need_note(book, co, "2025-11-12", who, opp)
    emit_note(book, co, "2026-01-01", "A contact left the company.", who, opp, "known", "contact_left")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Stalled"})


def STORIES_bramble(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_email(book, co, "2026-07-13", "click", who)
    emit_activity(book, co, "2026-10-14", "meeting_cancelled", who, co.opp_id, "The meeting was cancelled.")
    emit_note(book, co, "2026-10-14", "The meeting was cancelled.", who, co.opp_id, "known", "meeting_cancelled")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Interested"})


def STORIES_cinder(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_email(book, co, "2026-04-12", "click", who)
    emit_note(book, co, "2026-05-16", "They are not interested.", who, "", "known", "negative_reply")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Interested"})


def STORIES_lowland(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_email(book, co, "2025-11-12", "sent", who)
    emit_email(book, co, "2025-11-16", "open", who)
    emit_email(book, co, "2026-01-12", "unsubscribe", who)
    emit_note(book, co, "2026-01-12", "Please unsubscribe.", who, "", "known", "unsubscribe")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Aware"})


def STORIES_ostler(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2026-03-15", "click", who)
    emit_activity(book, co, "2026-07-13", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2026-07-13"
    need_note(book, co, "2026-07-13", who, opp)
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Stalled", "trend": "Stalled", "attention": "Reduce spend", "action_id": "A12"})


def STORIES_nimblepath(book: Book, co: Company) -> None:
    who = person_for(co, "Director of IT", visible=True, name="Lena Ortiz")
    opp = co.opp_id
    emit_activity(book, co, "2026-06-17", "inbound_inquiry", who, opp, "A director asked for a conversation.")
    co.progression_date = "2026-06-17"
    emit_note(book, co, "2026-06-17", "They need an AI controls review.", who, opp, "known", "need_confirmed")
    emit_email(book, co, "2026-10-24", "click", who)
    keep_warm(book, co, "2026-06-17", "2026-11-11", who, opp, False, staff=True)
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Qualified Lead", "attention": "Find out", "action_id": "A13"})


def STORIES_greycote(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_event(book, co, "2026-05-28", "conference", "industry_conferences", who, fuzzy="Greycot Mutual", label="Conference badge")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Target", "confidence": "Insufficient evidence", "attention": "Find out", "action_id": "A14"})


def STORIES_latefile(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2024-12-13", "sent", who)
    emit_email(book, co, "2024-12-20", "open", who)
    emit_event(book, co, "2025-05-09", "roundtable", "executive_roundtables", who, label="May roundtable")
    emit_activity(book, co, "2025-06-21", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-06-21"
    need_note(book, co, "2025-06-21", who, opp)
    emit_activity(book, co, "2025-08-01", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-08-01", opp)
    emit_proposal(book, co, "2025-09-12", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2025-09-12", opp, True)
    emit_verbal(book, co, "2025-10-13", who, opp)
    sign(book, co, "2025-11-09", opp)
    keep_warm(book, co, "2025-06-21", "2025-11-09", who, opp, True)


def STORIES_botopen(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_email(book, co, "2025-06-16", "open", who, bot=True)
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Target"})


def STORIES_plover(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_email(book, co, "2025-08-12", "click", who)
    emit_note(book, co, "2025-09-12", "They might have budget this year.", who, "", "hedge", "budget_confirmed")
    emit_note(book, co, "2025-09-26", "Money has been set aside for outside help.", who, "", "paraphrase", "")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Interested"})


def STORIES_reasonless(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2025-12-16", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-12-16"
    need_note(book, co, "2025-12-16", who, opp)
    emit_activity(book, co, "2026-01-21", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2026-01-21", opp)
    emit_proposal(book, co, "2026-03-03", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2026-03-03", opp, True)
    lose(book, co, "2026-04-13", opp, "")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Lost"})


def STORIES_umber(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_activity(book, co, "2025-09-15", "meeting_decider", who, opp, "Qualified meeting.")
    co.progression_date = "2025-09-15"
    need_note(book, co, "2025-09-15", who, opp)
    emit_activity(book, co, "2025-10-22", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-10-22", opp)
    emit_proposal(book, co, "2025-12-03", "sent", opp, "Proposal sent.")
    emit_proposal(book, co, "2026-01-16", "shortlist", opp, "Shortlist review.")
    emit_note(book, co, "2026-01-16", "Lost at the shortlist.", who, opp, "known", "lost_at_shortlist")
    lose(book, co, "2026-01-16", opp, "Lost at the shortlist.", hint="lost_shortlist")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Lost"})


def STORIES_elm(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    co.contract = "Engagement letter"
    co.fee = 340000
    emit_event(book, co, "2025-03-17", "conference", "industry_conferences", who, label="Tax client at the conference")
    emit_activity(book, co, "2025-04-29", "meeting_decider", who, opp, "The tax partner opened the door.")
    co.progression_date = "2025-04-29"
    need_note(book, co, "2025-04-29", who, opp)
    emit_activity(book, co, "2025-06-13", "discovery_meeting", who, opp, "Discovery.")
    standard_checks(book, co, "2025-06-13", opp)
    emit_proposal(book, co, "2025-08-01", "sent", opp, "Proposal sent.")
    maybe_quote(book, co, "2025-08-01", opp, True)
    emit_verbal(book, co, "2025-09-12", who, opp)
    sign(book, co, "2025-10-20", opp)
    keep_warm(book, co, "2025-04-29", "2025-10-20", who, opp, True)
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Signed Agreement", "attention": "Won"})


def STORIES_exposure(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_email(book, co, "2025-05-13", "sent", who)
    emit_ad(book, co, "2025-05-27")
    emit_ad(book, co, "2025-06-12", "click")
    emit_context(book, co, "2025-07-13", "news", "Local paper mentions the company.")
    emit_context(book, co, "2025-08-12", "job", "The company posted a finance role.")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Aware"})


def STORIES_fenwick(book: Book, co: Company) -> None:
    who = cfo(co)
    opp = co.opp_id
    emit_email(book, co, "2025-05-13", "sent", who)
    emit_email(book, co, "2025-06-23", "click", who)
    emit_web(book, co, "2025-07-13")
    fuzzy_who = person_for(co, "CFO", name="Elena Voss") if False else who
    emit_activity(book, co, "2026-07-27", "discovery_meeting", who, opp, "Discovery notes under a mistyped name.", fuzzy="Fenwik Goods")
    emit_crm(book, co, "2026-07-13", "Active Conversation", opp, "crm_claim", "")
    book.expected.append({"account_name": co.name, "review_date": "2026-11-11", "stage": "Interested", "confidence": "Insufficient evidence", "attention": "Find out", "action_id": "A14"})


def STORIES_lantern(book: Book, co: Company) -> None:
    who = person_for(co, "VP Finance", name="Alex Ruiz")
    co.fee = 72000
    co.contract = "Engagement letter"
    co.opp_name = "Paid discovery"
    opp1 = "LANTERN-1"
    co.opp_id = opp1
    emit_event(book, co, "2024-12-30", "conference", "industry_conferences", who, opp=opp1, label="Chance meeting at a conference")
    emit_activity(book, co, "2025-04-03", "discovery_meeting", who, opp1, "Discovery for a small paid review.")
    standard_checks(book, co, "2025-04-03", opp1, independence="")
    need_note(book, co, "2025-04-03", who, opp1)
    emit_proposal(book, co, "2025-06-03", "sent", opp1, "Proposal for a six-week discovery.", fee=72000, contract="Engagement letter")
    co.fee = 72000
    sign(book, co, "2025-07-24", opp1, fee=72000, contract="Engagement letter", name="Paid discovery")
    opp2 = "LANTERN-2"
    co.opp_id = opp2
    co.opp_name = "Follow-on assurance review"
    co.fee = 355000
    co.contract = "Master agreement and statement of work"
    co.progression_date = "2025-04-03"
    emit_activity(book, co, "2025-09-25", "discovery_meeting", who, opp2, "Scoping the follow-on.")
    emit_activity(book, co, "2025-10-30", "meeting_decider", who, opp2, "Follow-on working session.")
    standard_checks(book, co, "2025-09-25", opp2, independence="")
    emit_proposal(book, co, "2025-12-18", "sent", opp2, "Proposal for the follow-on.", fee=355000, contract=co.contract)
    maybe_quote(book, co, "2025-12-18", opp2, True)
    co.opp_name = "Follow-on assurance review"
    emit_verbal(book, co, "2026-01-20", who, opp2)
    sign(book, co, "2026-03-03", opp2, fee=355000, contract=co.contract, name="Follow-on assurance review")
    co.signature_date = "2026-03-03"
    co.reached = "proposal"
    book.expected += [
        {"account_name": co.name, "review_date": "2025-11-11", "stage": "Active Conversation"},
        {"account_name": co.name, "review_date": "2026-11-11", "stage": "Signed Agreement", "attention": "Won"},
    ]


def STORIES_barrow(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_referral(book, co, "2025-05-20", "partner_intro", "partner_introductions", co.opp_id)
    emit_email(book, co, "2025-06-12", "click", who)


def STORIES_nash(book: Book, co: Company) -> None:
    who = cfo(co)
    emit_event(book, co, "2025-07-24", "conference", "industry_conferences", who, label="Badge scan")


STORIES = {
    "abc": STORIES_abc,
    "ivenbrook": STORIES_ivenbrook,
    "alcott": STORIES_alcott,
    "pellam": STORIES_pellam,
    "hart": STORIES_hart,
    "sable": STORIES_sable,
    "quarry": STORIES_quarry,
    "redcedar": STORIES_redcedar,
    "brightspan": STORIES_brightspan,
    "marrow": STORIES_marrow,
    "oldwick": STORIES_oldwick,
    "vesper": STORIES_vesper,
    "drumlin": STORIES_drumlin,
    "keswick": STORIES_keswick,
    "hollisby": STORIES_hollisby,
    "yarrow": STORIES_yarrow,
    "bramble": STORIES_bramble,
    "cinder": STORIES_cinder,
    "lowland": STORIES_lowland,
    "ostler": STORIES_ostler,
    "nimblepath": STORIES_nimblepath,
    "greycote": STORIES_greycote,
    "latefile": STORIES_latefile,
    "botopen": STORIES_botopen,
    "plover": STORIES_plover,
    "reasonless": STORIES_reasonless,
    "umber": STORIES_umber,
    "elm": STORIES_elm,
    "exposure": STORIES_exposure,
    "fenwick": STORIES_fenwick,
    "lantern": STORIES_lantern,
    "barrow": STORIES_barrow,
    "nash": STORIES_nash,
}


def _second_pass(book: Book, companies: list[Company]) -> None:
    paraphrase_left = 12
    for co in companies:
        who = cfo(co) if co.people or co.story not in {"oldwick"} else None
        if who is None and co.people:
            who = co.people[0]
        if who is None:
            who = cfo(co)
        if co.webinar and co.story not in {"oldwick", "greycote", "botopen"}:
            when = add_days(co.progression_date, -15) if co.progression_date else "2025-09-23"
            if when < "2024-11-12":
                when = "2024-12-01"
            emit_content(book, co, when, "webinar", "webinars", "AI controls briefing", who)
        if co.linkedin and co.outcome != "target":
            emit_ad(book, co, "2025-01-13")
        if co.pre_download and co.outcome != "target":
            when = add_days(co.progression_date, -20) if co.progression_date else "2025-06-16"
            if when < "2024-11-12":
                when = "2024-11-29"
            emit_content(book, co, when, "download", "research_reports", "AI controls field notes", who)
        if co.signature_date and co.story != "oldwick":
            emit_content(book, co, add_days(co.signature_date, -10), "download", "research_reports", "Report downloaded before signature", who)
        elif co.post_download and co.progression_date:
            emit_content(book, co, add_days(co.progression_date, 21), "download", "research_reports", "Report downloaded after progress", who)
        if co.direct_mail and co.outcome != "target":
            emit_content(book, co, "2025-04-14", "mailer", "direct_mail", "Printed note", who)
        if co.on_list and co.outcome not in {"target"} and co.account_id.endswith(("1", "4", "7")):
            emit_web(book, co, "2025-03-16", program="thought_leadership", page="/insights")
        if co.progressed and co.story not in {"pellam"} and paraphrase_left > 0 and co.story not in {"abc", "plover"}:
            emit_note(book, co, "2026-02-16", "The team wants help checking their AI controls.", who, co.opp_id, "paraphrase", "")
            paraphrase_left -= 1
    # A few dinners on companies already in motion.
    dinners = [co for co in companies if co.reached == "proposal"][:8]
    for co in dinners:
        who = cfo(co)
        emit_event(book, co, "2026-02-26", "dinner", "client_dinners", who, label="Client dinner")


def _billing_and_contacts(book: Book, companies: list[Company]) -> None:
    for co in companies:
        if co.reached == "proposal":
            for role in INTERNAL + EXTERNAL:
                visible = not (co.story == "abc" and role == "General Counsel")
                person_for(co, role, visible=visible)
        elif co.progressed:
            for role in INTERNAL[:8]:
                person_for(co, role, visible=True)
        elif not co.people:
            person_for(co, "CFO", visible=co.outcome != "target")
        for index, who in enumerate(co.people, start=1):
            book.add(
                "crm_contacts.csv",
                {
                    "contact_id": book._id("P"),
                    "company_name": co.name,
                    "person_name": who.name,
                    "role": who.role,
                    "email": who.email,
                    "stale": "1" if who.stale else "0",
                    "left_date": who.left_date,
                    "influential": "1" if who.influential or who.role in {"General Counsel", "CFO"} else "0",
                    "marketing_visible": "1" if who.visible else "0",
                },
            )
            if who.visible and co.outcome != "target" and co.story not in {"greycote", "botopen", "oldwick"} and index <= 14:
                emit_email(book, co, "2025-02-19", "sent", who)
        if co.relationship == "current":
            service = "Audit" if co.story == "pellam" else "Tax"
            emit_billing(book, co, "2023-06-15", 48000, service)
            emit_billing(book, co, "2024-07-27", 51000, service)
            emit_billing(book, co, "2025-07-27", 53000, service)
        elif co.relationship == "former":
            emit_billing(book, co, "2022-06-15", 42000, "Tax")
            emit_billing(book, co, "2023-06-15", 44000, "Tax")


def _write(book: Book, companies: list[Company], cfg: dict) -> None:
    root = data_root()
    clean_dir = root / "clean"
    raw_dir = root / "raw"
    key_dir = root / "answer_key"
    for folder in (clean_dir, raw_dir, key_dir):
        folder.mkdir(parents=True, exist_ok=True)
    clean_tables = deepcopy(book.tables)
    for name, rows in clean_tables.items():
        _frame(rows).to_csv(clean_dir / name, index=False)
    messy = deepcopy(book.tables)
    _apply_mess(messy, companies)
    for name, rows in messy.items():
        _frame(rows).to_csv(raw_dir / name, index=False)
    _write_key(key_dir, book, companies)
    spend = sum(int(row["spend"]) for row in cfg["scenario"]["programs"])
    assert spend == 1_200_000


def _frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    cleaned = []
    for row in rows:
        cleaned.append({key: value for key, value in row.items() if not str(key).startswith("_")})
    return pd.DataFrame(cleaned)


# ----------------------------------------------------------------------------- client replies (tone only)
# Short messages the client wrote, for the tone reader. They are written to fit each company's story, so
# they show how the tone reading works; they do not show that tone predicts anything. They make no signal.

_WARM = [
    "Thank you for the session today. The team found it very helpful and we are keen to move forward.",
    "Thanks for the clear summary. We were impressed with the approach and look forward to the next step.",
    "Good conversation this week. I am confident this is a good fit for what the audit committee needs.",
    "We appreciate the quick turnaround. The scope looks strong and the committee is pleased.",
]
_PLAIN = [
    "We received the documents and will review them next week.",
    "I have passed the proposal to the committee. I will come back to you after their meeting.",
    "Noted. The steering group meets on the first Tuesday of the month.",
]
_TORN = [
    "Thanks for the proposal. We have some concerns about the timeline.",
    "The draft is helpful. Our finance team is still unsure about the fee.",
    "We appreciate the detail. Procurement is worried about the contract terms.",
]
_COLD = [
    "I am sorry for the slow reply. The committee is worried about cost and we cannot commit to a date.",
    "To be direct, we were disappointed with the fee and are hesitant to continue.",
    "We are frustrated by the delay on our side and unsure this can happen this year.",
]
_HOLD = [
    "This is on hold. The budget is frozen and I have no update on when that changes.",
    "Apologies, this has been postponed. I cannot commit to a new date.",
]
_SIGNING = [
    "Delighted to confirm we are ready to sign. The team is excited to get started.",
    "Happy to go ahead. Thank you for making this smooth.",
]
_STORY_REPLIES = {
    "ivenbrook": [
        ("2026-10-18", "Pleased to confirm we intend to go ahead. Thank you for a smooth process so far."),
        ("2026-11-04", "I am frustrated to report that procurement has delayed the paperwork. I am worried about the timing and cannot commit to a date."),
    ],
    "abc": [
        ("2026-06-05", "Thank you for the proposal. It looks strong and the committee is pleased."),
        ("2026-08-21", "Thanks for the update. We are keen to move forward once legal has read the terms."),
        ("2026-10-22", "Our general counsel has concerns about the indemnity wording. He would appreciate a walkthrough of the terms."),
    ],
    "alcott": [
        ("2025-08-01", "Thank you for the workshop. The team found it helpful."),
        ("2025-10-30", "We were disappointed with the revised fee. The committee is hesitant and I am unsure we can continue."),
    ],
}


def _pick(options: list[str], account_id: str, index: int) -> str:
    token = f"{account_id}:{index}".encode()
    return options[int(hashlib.sha256(token).hexdigest(), 16) % len(options)]


def _client_replies(book: Book, companies: list[Company]) -> None:
    """Uses no random numbers and runs last, so no other file changes."""
    deals: dict[str, list[dict]] = {}
    for row in book.tables["crm_opportunities.csv"]:
        deals.setdefault(row["company_name"], []).append(row)
    last_day = REVIEWS[-1]
    number = 0
    for co in companies:
        if not co.on_list or co.story == "fenwick":
            continue
        rows = sorted(deals.get(co.name, []), key=lambda row: row["occurred_at"])
        if co.story in _STORY_REPLIES:
            plan = list(_STORY_REPLIES[co.story])
        elif not rows:
            continue
        else:
            first, last = rows[0]["occurred_at"], rows[-1]["occurred_at"]
            closed = next((row["occurred_at"] for row in rows if row.get("outcome")), "")
            plan = [(add_days(first, 2), _pick(_WARM, co.account_id, 0))]
            if co.outcome == "signed" and closed:
                plan += [(add_days(closed, -20), _pick(_WARM, co.account_id, 1)), (add_days(closed, -3), _pick(_SIGNING, co.account_id, 2))]
            elif co.outcome.startswith("lost") and closed:
                plan += [(add_days(closed, -45), _pick(_TORN, co.account_id, 1)), (add_days(closed, -12), _pick(_COLD, co.account_id, 2))]
            elif co.outcome == "stalled":
                plan += [(add_days(last, 20), _pick(_PLAIN, co.account_id, 1)), (add_days(last, 60), _pick(_HOLD, co.account_id, 2))]
            elif co.outcome in {"open_verbal", "open_proposal"}:
                plan += [(add_days(last, -30), _pick(_PLAIN, co.account_id, 1)), (add_days(last, 3), _pick(_WARM, co.account_id, 2))]
            else:
                plan += [(add_days(last, 3), _pick(_PLAIN, co.account_id, 1))]
            # keep the order of the story: nothing before the first reply, nothing after the last review date
            plan = [(day, text) for day, text in plan if plan[0][0] <= day <= last_day]
        who = next((p for p in co.people if p.role == "CFO"), None) or next((p for p in co.people if p.role != "General Counsel"), None)
        seen_days = set()
        for day, text in sorted(plan):
            if day in seen_days:
                continue
            seen_days.add(day)
            number += 1
            book.tables["client_replies.csv"].append(
                {
                    "reply_id": f"CR-{number:05d}",
                    "company_name": co.name,
                    "person_name": who.name if who else "",
                    "role": who.role if who else "",
                    "occurred_at": day,
                    "received_at": day,
                    "body": text,
                }
            )


def _apply_mess(tables: dict, companies: list[Company]) -> None:
    # Late event lists, 5 to 9 days.
    for row in tables["event_attendance.csv"]:
        token = row["event_id"].encode()
        delay = 5 + (int(hashlib.sha256(token).hexdigest(), 16) % 5)
        row["received_at"] = add_days(row["occurred_at"], delay)
    # Client status written many ways.
    for index, row in enumerate(tables["target_accounts.csv"]):
        rel = {"Current": "current", "Former": "former", "New": "new"}[row["client_status"]]
        row["client_status"] = STATUS_VARIANTS[rel][index % len(STATUS_VARIANTS[rel])]
    # Duplicate a slice of email rows.
    extras = []
    for row in tables["email_events.csv"][:40]:
        copy = dict(row)
        copy["event_id"] = row["event_id"] + "-DUP"
        extras.append(copy)
    tables["email_events.csv"].extend(extras)
    # Bot opens sprinkled on top of the planted Botopen row.
    for index, row in enumerate(tables["email_events.csv"][:25]):
        if row.get("event_type") == "open":
            row["is_bot"] = "1"
            row["user_agent"] = "GoogleImageProxy"
    # Personal and ISP rows that should stay unmatched.
    tables["email_events.csv"].append(
        {
            "event_id": "EM-PERSONAL",
            "company_name": "",
            "email": "sam.rivera@gmail.com",
            "person_name": "Sam Rivera",
            "event_type": "open",
            "occurred_at": "2025-05-16",
            "received_at": "2025-05-16",
            "program_id": "email_outreach",
            "is_bot": "0",
            "user_agent": "Gmail",
            "opportunity_id": "",
        }
    )
    tables["web_visits.csv"].append(
        {
            "visit_id": "WEB-ISP",
            "company_name": "",
            "domain": "",
            "occurred_at": "2025-05-17",
            "received_at": "2025-05-17",
            "program_id": "website",
            "referrer": "",
            "page": "/",
        }
    )
    tables["email_events.csv"].append(
        {
            "event_id": "EM-ISP",
            "company_name": "",
            "email": "pat.lee@comcast.net",
            "person_name": "Pat Lee",
            "event_type": "click",
            "occurred_at": "2025-05-18",
            "received_at": "2025-05-18",
            "program_id": "email_outreach",
            "is_bot": "0",
            "user_agent": "Outlook",
            "opportunity_id": "",
        }
    )
    # Unknown company visits.
    for index in range(40):
        tables["web_visits.csv"].append(
            {
                "visit_id": f"WEB-UNK-{index}",
                "company_name": "",
                "domain": "",
                "occurred_at": "2025-06-16",
                "received_at": "2025-06-16",
                "program_id": "website",
                "referrer": "https://www.google.com/",
                "page": "/insights",
            }
        )
    # A near miss that should sit in the review queue, not a link.
    tables["web_visits.csv"].append(
        {
            "visit_id": "WEB-REVIEW",
            "company_name": "Oldwick Mut",
            "domain": "",
            "occurred_at": "2025-09-12",
            "received_at": "2025-09-12",
            "program_id": "website",
            "referrer": "https://www.google.com/",
            "page": "/",
        }
    )


def _write_key(folder: Path, book: Book, companies: list[Company]) -> None:
    with (folder / "companies.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["account_id", "account_name", "journey", "outcome", "relationship", "tier", "on_target_list", "progressed", "story"])
        writer.writeheader()
        for co in companies:
            writer.writerow(
                {
                    "account_id": co.account_id,
                    "account_name": co.name,
                    "journey": co.journey,
                    "outcome": co.outcome,
                    "relationship": co.relationship,
                    "tier": co.tier,
                    "on_target_list": int(co.on_list),
                    "progressed": int(co.progressed),
                    "story": co.story,
                }
            )
    with (folder / "expected_assessments.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["account_name", "review_date", "stage", "trend", "confidence", "attention", "action_id"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in book.expected:
            writer.writerow({key: row.get(key, "") for key in fields})
    with (folder / "notes_truth.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["note_id", "category", "signal", "account_name"])
        writer.writeheader()
        writer.writerows(book.notes_truth)
    checklist = [
        "duplicate email rows",
        "event lists received 5 to 9 days late",
        "client status written many ways",
        "bot or mail-app opens",
        "personal email left unmatched",
        "internet provider email left unmatched",
        "fuzzy company name kept as a probable match",
        "near-miss name left for review",
        "website visits with no company",
        "loss with no reason",
        "stale CRM contact",
    ]
    with (folder / "mess_checklist.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["issue"])
        writer.writeheader()
        for item in checklist:
            writer.writerow({"issue": item})


def main() -> None:
    generate()


if __name__ == "__main__":
    main()
