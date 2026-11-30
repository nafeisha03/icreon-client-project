"""Link each row to a company. Probable links stay linked and are marked probable."""

from __future__ import annotations

from calder_abm.config_loader import load_all
from calder_abm.db import insert_many
from calder_abm.util import dumps, email_domain, loads, name_score, norm_name


def run(conn) -> None:
    cfg = load_all()
    scenario = cfg["scenario"]
    identity = scenario["identity"]
    probable_min = float(identity["probable_min"])
    review_min = float(identity["review_min"])
    personal = set(identity["personal_domains"])
    isp = set(identity["isp_domains"])
    blocked_domains = personal | isp
    off_types = set(scenario["off_list_record_types"])
    alias_map = {}
    for label, aliases in cfg["source_mappings"]["relationship_aliases"].items():
        for alias in aliases:
            alias_map[str(alias).strip().lower()] = label.lower()

    records = [dict(row) for row in conn.execute("SELECT * FROM records ORDER BY record_id")]
    accounts = []
    aliases = []
    matches = []
    contacts = []
    issues = []
    by_norm = {}
    by_domain = {}

    def add_account(account: dict, alias_name: str, confidence: str) -> None:
        accounts.append(account)
        key = norm_name(account["account_name"])
        if key:
            by_norm[key] = account
        if account.get("domain"):
            by_domain[account["domain"].lower()] = account
        if alias_name:
            aliases.append(
                {
                    "account_id": account["account_id"],
                    "alias": alias_name,
                    "confidence": confidence,
                }
            )

    for record in records:
        if record["record_type"] != "target_account":
            continue
        attrs = loads(record["attributes_json"])
        relationship = alias_map.get((attrs.get("relationship_raw") or "").strip().lower(), "unknown")
        account = {
            "account_id": attrs.get("source_account_id") or f"ROW-{record['record_id']}",
            "account_name": record["account_name"],
            "domain": (record.get("domain") or "").lower() or None,
            "tier": attrs.get("tier") or "",
            "relationship": relationship,
            "on_target_list": 1,
            "industry": attrs.get("industry") or "",
            "annual_revenue": _opt_int(attrs.get("annual_revenue")),
            "employee_count": _opt_int(attrs.get("employee_count")),
            "geography": attrs.get("geography") or "",
            "tech_budget": _opt_int(attrs.get("tech_budget")),
            "company_size": attrs.get("company_size") or "",
            "created_from": "target_list",
            # Who looks after the company at the firm, as written on the target list. Never guessed.
            "owner": (attrs.get("owner") or "").strip(),
        }
        add_account(account, record["account_name"], "confident")
        matches.append(_match(record["record_id"], account["account_id"], "target_list", "confident", 1.0, "On the target list."))

    pending = []
    for record in records:
        if record["record_type"] == "target_account":
            continue
        domain = email_domain(record.get("email"))
        named = norm_name(record.get("account_name"))
        if domain in blocked_domains and not named:
            code = "UNMATCHED_ISP" if domain in isp else "UNMATCHED_PERSONAL_EMAIL"
            detail = "A personal or internet-provider email was left unmatched."
            if domain in isp:
                detail = "An internet-provider email was left unmatched."
            elif domain in personal:
                detail = "A personal email was left unmatched."
            issues.append(_dq(record, code, detail))
            matches.append(_match(record["record_id"], None, "unmatched", "unmatched", 0, detail))
            continue
        found = _find(record, by_norm, by_domain, blocked_domains, probable_min, review_min)
        if found["confidence"] in {"confident", "probable"}:
            matches.append(_match(record["record_id"], found["account_id"], found["method"], found["confidence"], found["score"], found["detail"]))
            if found["confidence"] == "probable":
                aliases.append({"account_id": found["account_id"], "alias": record.get("account_name") or "", "confidence": "probable"})
                issues.append(_dq(record, "FUZZY_NAME", found["detail"]))
            if record["record_type"] != "client_reply":  # read for tone only; it adds no contact
                _remember_contact(contacts, found["account_id"], record)
            continue
        if found["confidence"] == "review":
            matches.append(_match(record["record_id"], None, "review", "review", found["score"], found["detail"]))
            issues.append(_dq(record, "NEEDS_REVIEW", found["detail"]))
            continue
        if record["record_type"] in off_types and named:
            pending.append(record)
        else:
            matches.append(_match(record["record_id"], None, "unmatched", "unmatched", found["score"], "No company match."))
            if named or record.get("email"):
                issues.append(_dq(record, "UNMATCHED", "This row could not be linked to a company."))

    grouped = {}
    for record in pending:
        grouped.setdefault(norm_name(record.get("account_name")), []).append(record)
    for index, key in enumerate(sorted(grouped), start=1):
        sample = grouped[key][0]
        account = {
            "account_id": f"OFF-{index:03d}",
            "account_name": sample.get("account_name"),
            "domain": (sample.get("domain") or "").lower() or None,
            "tier": "Off-list",
            "relationship": "off_list",
            "on_target_list": 0,
            "industry": "",
            "annual_revenue": None,
            "employee_count": None,
            "geography": "",
            "tech_budget": None,
            "company_size": "",
            "created_from": "off_list",
            "owner": "",
        }
        add_account(account, sample.get("account_name") or "", "confident")
        for record in grouped[key]:
            matches.append(
                _match(
                    record["record_id"],
                    account["account_id"],
                    "off_list",
                    "confident",
                    1.0,
                    "This company was not on the original target list. The rows were linked together.",
                )
            )
            _remember_contact(contacts, account["account_id"], record)

    for record in records:
        if record["record_type"] != "contact":
            continue
        # Contacts already remembered when matched. Stale ones still need a quality note.
        attrs = loads(record["attributes_json"])
        if str(attrs.get("stale") or "") in {"1", "true", "yes"} or attrs.get("left_date"):
            issues.append(_dq(record, "STALE_CONTACT", "A CRM contact is stale or has left."))

    insert_many(conn, "accounts", accounts)
    insert_many(conn, "account_aliases", aliases)
    insert_many(conn, "identity_matches", matches)
    # Deduplicate contacts by account + name.
    unique = {}
    for contact in contacts:
        key = (contact["account_id"], (contact.get("person_name") or "").lower())
        if key[1] and key not in unique:
            unique[key] = contact
    insert_many(conn, "contacts", list(unique.values()))
    if issues:
        start = conn.execute("SELECT COALESCE(MAX(issue_id), 0) FROM data_quality_issues").fetchone()[0]
        for offset, issue in enumerate(issues, start=1):
            issue["issue_id"] = start + offset
        insert_many(conn, "data_quality_issues", issues)


def _opt_int(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _find(record, by_norm, by_domain, blocked_domains, probable_min, review_min) -> dict:
    named = norm_name(record.get("account_name"))
    if named and named in by_norm:
        account = by_norm[named]
        return {"account_id": account["account_id"], "method": "exact_name", "confidence": "confident", "score": 1.0, "detail": "Exact company name."}
    domain = (record.get("domain") or "").lower()
    mail_domain = email_domain(record.get("email"))
    for candidate in (domain, mail_domain):
        if candidate and candidate not in blocked_domains and candidate in by_domain:
            account = by_domain[candidate]
            return {"account_id": account["account_id"], "method": "domain", "confidence": "confident", "score": 1.0, "detail": "Company email domain."}
    best = None
    best_score = 0.0
    if named:
        for key, account in by_norm.items():
            score = name_score(named, key)
            if score > best_score:
                best_score = score
                best = account
    if best and best_score >= probable_min:
        return {
            "account_id": best["account_id"],
            "method": "fuzzy_name",
            "confidence": "probable",
            "score": round(best_score, 3),
            "detail": f"Probable match to {best['account_name']} (score {best_score:.2f}).",
        }
    if best and best_score >= review_min:
        return {
            "account_id": None,
            "method": "review",
            "confidence": "review",
            "score": round(best_score, 3),
            "detail": f"Close to {best['account_name']} but not linked (score {best_score:.2f}).",
        }
    return {"account_id": None, "method": "none", "confidence": "unmatched", "score": round(best_score, 3), "detail": "No company match."}


def _remember_contact(contacts, account_id, record) -> None:
    if not record.get("person_name"):
        return
    attrs = loads(record["attributes_json"])
    from calder_abm.stages import is_decider
    from calder_abm.config_loader import load_all

    role = record.get("role") or ""
    contacts.append(
        {
            "account_id": account_id,
            "person_name": record.get("person_name"),
            "role": role,
            "email": record.get("email"),
            "decision_maker": 1 if is_decider(role, load_all()) else 0,
            "influential": 1 if str(attrs.get("influential") or "") in {"1", "true", "yes"} or is_decider(role, load_all()) else 0,
            "stale": 1 if str(attrs.get("stale") or "") in {"1", "true", "yes"} else 0,
            "left_date": attrs.get("left_date") or None,
            "seen_by_marketing": 0,
        }
    )


def _match(record_id, account_id, method, confidence, score, detail) -> dict:
    return {
        "record_id": record_id,
        "account_id": account_id,
        "method": method,
        "confidence": confidence,
        "score": score,
        "detail": detail,
    }


def _dq(record, code, detail) -> dict:
    return {
        "raw_id": record.get("raw_id"),
        "record_id": record.get("record_id"),
        "issue_code": code,
        "severity": "note",
        "detail": detail,
        "source_file": record.get("source_file"),
        "occurred_at": record.get("occurred_at"),
    }
