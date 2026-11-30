"""Calder Hollis dashboard: the one product. It reads the local database. A model is called in two places
only, each after the cost is shown and a person confirms: the Open data page's Read with AI button, and a
new question in "Ask about this company" on the Account page."""

from __future__ import annotations

import html
import re
from collections import Counter
from datetime import date

import streamlit as st
import streamlit.components.v1 as components

from calder_abm.db import is_current
from calder_abm.text import COPY, stage_label
from calder_abm.util import loads
from dashboard import access, book, partners, ui
from dashboard.queries import (
    account_tones,
    ai_draft,
    contacts,
    credit_notice,
    failures,
    marketing,
    marketing_measures,
    measurements,
    newer_records,
    open_db,
    pipeline_rows,
    program_touches,
    quality,
    reviews,
    signals_for,
    stage_counts_by_review,
    stage_history,
    statements,
    summary,
    tone_texts,
    trace,
)
from dashboard.views import account as account_view
from dashboard.views import frame, monday, pipeline, sign_in, today
from dashboard.views.words import long_dates as _long_dates
from dashboard.views.words import name_list as _name_list

# Every page the app can build. Which of them a person sees is decided by their role (config/roles.yaml).
CLOSED_STAGES = ("Signed Agreement", "Lost")
PAGES = [frame.TODAY, "Pipeline", "Account", "Overview", partners.PAGE, "Marketing", "Open data"]

# Said once, in the sidebar, instead of under every table.
ALWAYS = frame.ALWAYS
HOW_IT_WORKS = (
    "Every line comes from a record or a written rule: Known is on a record, Inferred is a rule's conclusion, "
    "and Unknown is a question still open. "
    "A record counts only once it had happened and had arrived by the review date. "
    "Marketing figures are associations; they do not show that a program caused a sale."
)


def main() -> None:
    st.set_page_config(page_title="Calder Hollis · AI Assurance and Controls", layout="wide")
    st.markdown(ui.CSS, unsafe_allow_html=True)
    st.markdown(
        f'<div class="ch-brand"><span class="firm">{ui.esc(frame.FIRM)}</span><span class="line">{ui.esc(frame.LINE)}</span></div>',
        unsafe_allow_html=True,
    )
    user = access.find(st.session_state.get("user_id"))
    if not user:
        _sign_in()
        return
    try:
        with st.spinner("Adding your files to the account list…"):
            book.ensure()
    except book.BookError as exc:
        st.error(str(exc))
    db_path = book.current_db()
    if not db_path.exists():
        st.error("The database is not here yet.")
        st.write("From the project folder, create the records and then start this page again.")
        st.code("python -m calder_abm.pipeline\nstreamlit run app.py")
        st.write("Or run `bash start.sh`. That creates the environment, builds the database if it is missing, and opens this page.")
        return
    if not is_current(db_path):
        # A database from an older version can lack a column a page needs, and its answers are not today's rules.
        st.error("The account list on this computer was built by an older version of the tool, so these pages cannot read it.")
        st.write("Build it again from the project folder. It takes a few seconds. Nothing you added is lost.")
        st.code("python -m calder_abm.pipeline\nstreamlit run app.py")
        st.write("Or run `bash start.sh`. It builds the list again whenever the rules have changed, then opens this page.")
        return
    conn = open_db(db_path)
    dates = reviews(conn)
    if not dates:
        st.error("The database has no review dates. Run python -m calder_abm.pipeline.")
        return
    info = book.manifest() if db_path == book.book_db() else {}
    pages = [name for name in access.pages(user) if name in PAGES]
    if st.session_state.get("page") not in pages:
        st.session_state["page"] = pages[0]
    with st.sidebar:
        # who is signed in, and a quiet way out beside the name: it is not one of the page's actions
        who, out = st.columns([2.4, 1], vertical_alignment="center")
        who.markdown(f"**{_md(user['name'])}**  \n{_md(access.role_label(user))}", unsafe_allow_html=True)
        if out.button("Sign out", key="sign_out"):
            _sign_out()
            st.rerun()
        # the pages as a menu: the style sheet draws the one that is open as a tab and hides the round marks
        page = st.radio("Page", pages, key="page", label_visibility="collapsed") if len(pages) > 1 else pages[0]
        review = st.selectbox("Review date", dates, index=len(dates) - 1, format_func=lambda iso: _review_label(iso, dates[-1]))
        if book.moved_line(info):
            st.caption(book.moved_line(info))  # today follows the data: the newest added record set this date
        _morning_file(user)  # this morning's export, added from here by a person whose role allows it
        if access.scope(user) == "all" or "Open data" in pages:
            st.caption(book.summary_line())
        st.caption(ALWAYS)
        with st.expander("How it works"):
            st.write(HOW_IT_WORKS)
        if access.can_export(user):
            _export()
    if page == frame.TODAY:
        _monday(conn, dates, review, user, info)
    elif page == "Pipeline":
        _pipeline(conn, review, info, user)
    elif page == "Account":
        _account(conn, review, info, user)
    elif page == "Overview":
        _overview(conn, dates, review)
    elif page == "Marketing":
        _marketing(conn, review)
    elif page == partners.PAGE:
        _partners(conn, dates, review, user, info)
    else:
        _open_data(conn, review, user)
    conn.close()


def _sign_in() -> None:
    """One view per kind of user. A prototype sign-in: the people and passcodes are in config/roles.yaml."""
    people = access.offered()
    left, right = st.columns([1.1, 1.4], gap="large")
    if len(people) == 1:
        # one user, the account leader: the four answers the tool gives for each company, as the read-me says them
        with right:
            _html(
                f'<div class="ch-four"><p class="lead">{ui.esc(sign_in.FOUR_LEAD)}</p>'
                f"<ul>{''.join(f'<li>{ui.esc(question)}</li>' for question in sign_in.FOUR)}</ul>"
                f'<p class="foot">{ui.esc(sign_in.FOUR_FOOT)}</p></div>'
            )
    with left:
        st.subheader(sign_in.TITLE)
        chosen = st.selectbox(
            sign_in.WHO,
            [user["id"] for user in people],
            format_func=lambda user_id: f"{access.find(user_id)['name']} · {access.role_label(access.find(user_id))}",
            key="sign_in_user",
        )
        passcode = st.text_input(sign_in.PASSCODE, type="password", key="sign_in_passcode")
        if st.button(sign_in.BUTTON, type="primary"):
            user = sign_in.check(chosen, passcode)
            if user:
                _sign_out()
                st.session_state["user_id"] = user["id"]
                st.rerun()
            st.error(sign_in.NO_MATCH)
        st.caption(sign_in.note(people))


def _sign_out() -> None:
    """Forget who was signed in and everything they had open."""
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def _export() -> None:
    page = book.page_path()
    if not page.exists():
        return
    st.download_button(
        "Download the partner page",
        data=page.read_bytes(),
        file_name="Calder-Hollis-Partner-View.html",
        mime="text/html",
        help="An offline copy of this list, as one HTML file that opens in any browser with no internet.",
    )


# ----------------------------------------------------------------------------- small helpers


def _md(text: str) -> str:
    """Keep dollar amounts as text. Streamlit reads $...$ as math."""
    body = html.escape(text or "")
    body = body.replace("$", "&#36;")
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", body)


def _say(text: str) -> None:
    st.markdown(_md(text), unsafe_allow_html=True)


def _note(text: str) -> None:
    st.caption(_md(text), unsafe_allow_html=True)


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def _review_label(iso: str, last: str = "") -> str:
    months = {"2025-05-12": "month 6", "2025-11-11": "month 12", "2026-05-12": "month 18", "2026-11-11": "month 24"}
    extra = months.get(iso)
    label = ui.long_date(iso)
    if not extra and iso > max(months):
        # later than the demonstration: a day on which added records start to count; the last is the newest record's day
        extra = "newest record" if iso == last or not last else "added records"
    return f"{label} ({extra})" if extra else label


def _labels() -> dict[str, str]:
    return {stage: stage_label(stage) for stage in ui.STAGE_ORDER}


# ----------------------------------------------------------------------------- Today

ROW = [7, 1]  # a line and its Open button: the same two widths on every page, so the right edges line up


def _open_company(name: str) -> None:
    st.session_state["account"] = name
    st.session_state["page"] = "Account"


def _monday(conn, dates: list[str], review: str, user: dict, info: dict | None = None) -> None:
    """The account leader's first page: what needs them this week, in the order to do it, what changed
    since the last review, and what can wait. Every line is one the rules already wrote; nothing new is decided here."""
    found = monday.sort_out(conn, dates, review, user)
    rows = found.rows
    first_name = (user.get("name") or "").split(" ")[0]
    if not rows:
        st.info(monday.NONE_AT_ALL if access.scope(user) == "all" else monday.NONE_OF_YOURS)
        return
    act, push, find, last_call, rest = (found.groups[key] for key in monday.KINDS)
    needed = found.needed
    before, moved, fresh = found.before, found.moved, found.fresh

    _html(
        f'<div class="ch-head"><h2>Good morning, {ui.esc(first_name)}.</h2></div>'
        f'<p class="ch-lede">Your briefing as of {ui.esc(ui.long_date(review))}. '
        f"{len(rows)} companies are yours. {len(needed)} need you this week.</p>"
    )
    # the one-word headings, and under each the playbook's own sentence for that attention label
    words = monday.words()
    head = words["headings"]
    colour = words["colours"]
    # the sentence above as a picture: one mark for each company, in the colour of what it needs this week
    _html(_week_strip((("act", act), ("push", push), ("find", find), ("last_call", last_call), ("rest", rest)), head, colour))
    # the four counts, from monday.tiles as on the React page. The first two count different things and show it:
    # what he does this week (a chip for each heading, its count, its word and its colour), and where the open
    # pursuits stand (a dot for each stage, its word and its count), with how many of those need him this week
    tiles = monday.tiles(found, words)

    def _tile_line(tile: dict) -> str:
        if tile.get("parts"):
            return "".join(f'<span class="ch-kind" style="background:{part["colour"]}">{ui.esc(part["text"])}</span>' for part in tile["parts"])
        if tile.get("stages"):
            dots = "".join(f'<span class="ch-stage-n"><i style="background:{stage["dot"]}"></i>{ui.esc(stage["text"])} <b>{stage["n"]}</b></span>' for stage in tile["stages"])
            return dots + (f'<span class="ch-both">{ui.esc(tile["both"])}</span>' if tile.get("both") else "")
        return ui.esc("Nothing this week" if "parts" in tile else tile["line"])

    _html(
        '<div class="ch-tiles four">'
        + "".join(f'<div class="ch-tile"><p class="label">{ui.esc(tile["label"])}</p><p class="big">{ui.esc(tile["value"])}</p><p class="value">{_tile_line(tile)}</p></div>' for tile in tiles)
        + "</div>"
    )

    # what the file added from the sidebar this morning held, or what went back after Start again
    _morning_said()
    if access.can_start_again(user):
        _removed_card()

    # first what he has to do, under one coloured word each; what arrived and the proof come after it
    number = 0
    for key, items, dark in (("act", act, True), ("push", push, False), ("find", find, False), ("last_call", last_call, False)):
        if not items:
            continue
        number += 1
        _html(_kind_heading(number, head[key], colour[key], len(items), words["lines"][key]))
        for row in items:
            card, button = st.columns(ROW, vertical_alignment="center")
            with card:
                _html(f'<div class="ch-rowc">{_monday_card(row, dark, colour[key])}</div>')
            button.button("Open", key=f"monday-open-{row['account_id']}", on_click=_open_company, args=(row["account_name"],), help=f"Open {row['account_name']}", use_container_width=True)
    if not needed:
        st.success("Nothing needs you this week.")

    # what changed since the last review date
    if before:
        number += 1
        _html(_kind_heading(number, head["changed"], colour["changed"], len(moved) + len(fresh), f"Since {ui.long_date(before)}: the companies whose stage is different now."))
        lines = [_moved_line(row, old) for row, old in moved]
        lines += [f"<b>{ui.esc(row['account_name'])}</b> is new on your list." for row in fresh]
        cooling = monday.cooling_line(conn, review, rows)
        if cooling:
            lines.append(ui.esc(cooling))
        body = "".join(f"<li>{line}</li>" for line in lines) or "<li>No company of yours changed stage.</li>"
        _html(f'<div class="ch-card ch-kinded" style="border-left-color:{colour["changed"]}"><ul class="ch-facts">{body}</ul></div>')

    # what arrived about these companies, day by day, each line opening its record
    _day_by_day_card(conn, rows, review)

    # what can wait
    if rest:
        with st.expander(monday.hold_summary(head["rest"], len(rest))):
            for group in monday.hold(rest):
                _say(f"**{group['step']}** {_name_list([item['name'] for item in group['companies']], limit=40)}.")

    # the proof, folded: what the added files hold for these companies, and what is different because of them
    if (info or {}).get("fresh") or (info or {}).get("from_files"):
        with st.expander("What the added files changed, company by company"):
            _fresh_card(rows, review, info or {}, "your companies")

    # where this comes from
    said = monday.where(conn, rows, before, review)
    if said:
        _note(said)


def _week_strip(groups: tuple, head: dict, colour: dict) -> str:
    """The account leader's companies as one row of marks: one mark a company, grouped and coloured by what it
    needs this week, with the heading's word under each group. Hover a mark for the company and its step.
    Nothing is counted here that the page does not count below."""
    parts, place, said = [], 0, []
    for key, items in groups:
        if not items:
            continue
        marks = []
        for row in items:
            tip = f"{row['account_name']}: {row['title'] or row['label']}"
            marks.append(f'<i class="{"hold" if key == "rest" else "due"}" title="{ui.esc(tip)}" style="background:{colour[key]};animation-delay:{place * 16}ms"></i>')
            place += 1
        said.append(f"{len(items)} {head[key].lower()}")
        parts.append(f'<div class="g"><div class="m">{"".join(marks)}</div><span style="color:{colour[key]}">{ui.esc(head[key])}</span></div>')
    return f'<div class="ch-week" role="img" aria-label="{ui.esc(str(place))} companies: {ui.esc(", ".join(said))}">{"".join(parts)}</div>'


def _kind_heading(number: int, word: str, colour: str, count: int, line: str) -> str:
    """A heading of Today: its number, its one word in its colour, how many companies are under it, and one line."""
    return (
        f'<div class="ch-kind-h" role="heading" aria-level="4" style="color:{colour};border-bottom-color:{colour}">{number}. {ui.esc(word)}<span class="n" style="background:{colour}">{count}</span></div>'
        f'<p class="ch-kind-line">{ui.esc(line)}</p>'
    )


def _morning_file(user: dict) -> None:
    """In the sidebar: add this morning's export. The same intake reads it as on Open data, with the AI off,
    and the one list is built again. Nothing is decided here; what was read is said on Today."""
    if not access.can_add(user):
        return
    turn = st.session_state.get("morning_turn", 0)  # a new number after each file gives an empty uploader
    by = user.get("name") or ""
    packages = _data_packages()
    if packages:
        # the morning files that came with the tool: one press, no file chooser
        st.selectbox("This week's data package", [name for name, _path in packages], format_func=_package_words, key=f"morning_package_{turn}")
        st.button("Add the data package", type="primary", key="morning_add_package", on_click=_morning_add_package, args=(by, turn))
    elif _package_folder().is_dir():
        st.caption("Every data package is on the list.")
    with st.expander("Add a file of your own"):
        uploads = st.file_uploader(
            "Add a file of your own",
            type=["csv", "xlsx", "xlsm"],
            accept_multiple_files=True,
            key=f"morning_files_{turn}",
            label_visibility="collapsed",
            help="An export of meetings, proposals, notes, deals or client messages (CSV or Excel). It is read by the same rules as every "
            "other file, with the AI off, and nothing is guessed. Files added by mistake come off the list again with Start again.",
        )
        st.caption("A CSV or Excel export. It is read by the same rules as every other file.")
        st.button("Add to the account list", type="primary", key="morning_add", disabled=not uploads, on_click=_morning_add, args=(by, turn))
    _start_again(user)


_package_folder = today.package_folder
_data_packages = today.packages
_package_words = today.package_words


def _morning_add_package(by: str, turn: int) -> None:
    """The data package chosen in the sidebar is added: the same steps as for a file that was chosen by hand."""
    from dashboard import open_data

    name = st.session_state.get(f"morning_package_{turn}")
    path = next((path for known, path in _data_packages() if known == name), None)
    if path is None:
        return
    try:
        st.session_state["morning_result"] = _add_to_list([(path.name, path.read_bytes())], "", by)
        st.session_state["morning_turn"] = turn + 1
    except (OSError, open_data.OpenDataError, book.BookError) as exc:
        st.session_state["morning_result"] = {"error": f"{exc} Nothing from it was stored."}
    st.session_state.pop("removed_result", None)
    st.session_state["page"] = frame.TODAY


def _start_again(user: dict) -> None:
    """In the sidebar, folded: take every added file and every note written here off the list, after a
    confirmation. The list is then the demonstration alone again; the demonstration files are never touched."""
    if not access.can_start_again(user):
        return
    words = (today.box(user) or {}).get("start_again")
    if not words:
        return
    with st.expander(words["label"]):
        st.caption(words["text"])
        if st.button(words["button"], key="start-again"):
            st.session_state["confirm_start_again"] = True
        if st.session_state.get("confirm_start_again"):
            st.warning(words["confirm"])
            st.button(words["yes"], key="start-again-yes", type="primary", on_click=_start_again_yes, args=(access.pages(user)[0],))
            if st.button(words["no"], key="start-again-no"):
                st.session_state.pop("confirm_start_again", None)
                st.rerun()


def _start_again_yes(first_page: str) -> None:
    """Start again was confirmed: everything that was added leaves the list, and the person is on their first page."""
    runs = today.added_runs()
    st.session_state.pop("confirm_start_again", None)
    if runs and _take_off(runs, today.start_again_what(runs), spin=False):
        st.session_state.pop("morning_result", None)
        st.session_state["morning_turn"] = st.session_state.get("morning_turn", 0) + 1
        st.session_state["page"] = first_page


def _take_off(chosen: list[dict], what: str, spin: bool = True) -> bool:
    """Take data sets off the list and build it again from what is left. What went back is kept for the page."""
    from contextlib import nullcontext

    from dashboard import open_data

    try:
        with st.spinner("Building the list again…") if spin else nullcontext():
            gone = today.take_off(chosen, what)
    except (open_data.OpenDataError, book.BookError) as exc:
        st.session_state["morning_result"] = {"error": str(exc)} if not spin else st.session_state.get("morning_result")
        if spin:
            st.error(str(exc))
        return False
    st.session_state["removed_result"] = gone
    st.session_state.pop("confirm_delete", None)
    st.session_state.pop("open_result", None)
    return True


def _morning_add(by: str, turn: int) -> None:
    """The Add button in the sidebar was pressed: read the chosen files, build the list again, and go to Today."""
    from dashboard import open_data

    uploads = st.session_state.get(f"morning_files_{turn}") or []
    if not uploads:
        return
    try:
        st.session_state["morning_result"] = _add_to_list([(f.name, f.getvalue()) for f in uploads], "", by)
        st.session_state["morning_turn"] = turn + 1
    except (open_data.OpenDataError, book.BookError) as exc:
        st.session_state["morning_result"] = {"error": f"{exc} Nothing from it was stored."}
    st.session_state.pop("removed_result", None)
    st.session_state["page"] = frame.TODAY


def _morning_said() -> None:
    """On Today, after a file was added from the sidebar: what was read, and what was not."""
    done = st.session_state.get("morning_result")
    if not done:
        return
    if done.get("error"):
        st.error(done["error"])
        return
    words = today.said(done)
    st.success(f"**{words['label']}** {words['after']} {words['hint']}".replace("$", "\\$"))
    with st.expander(words["lines_title"]):
        for line in words["lines"]:
            _say(line)


ASK_AGAIN = today.ASK_AGAIN


def _day_by_day_card(conn, rows: list[dict], review: str) -> None:
    """What changed, day by day (monday.days): the records that arrived about these companies, newest day first. Each
    line is one record, in the sentence the rules already wrote for it, and opens to the row as it is in the file."""
    card = monday.days(conn, rows, review)
    if not card["days"]:
        _html(f'<div class="ch-card ch-days"><h3>{ui.esc(card["title"])}</h3><p class="ch-note" style="margin:0">{ui.esc(card["empty"])}</p></div>')
        return
    blocks = []
    for day in card["days"]:
        lines = "".join(f"<li>{_day_line(item)}</li>" for item in day["records"])
        if day["more"]:
            lines += f'<li class="ch-note">{ui.esc(day["more"])}</li>'
        head = f"<b>{ui.esc(day['head'])}</b> · {ui.esc(day['count'])}"
        blocks.append(f'<details class="ch-day"{" open" if day["open"] else ""}><summary>{head}</summary><ul class="ch-sources">{lines}</ul></details>')
    _html(f'<div class="ch-card ch-days"><h3>{ui.esc(card["title"])}</h3><p class="ch-note" style="margin:0 0 8px">{ui.esc(card["note"])}</p>{"".join(blocks)}</div>')


def _day_line(item: dict) -> str:
    """One record on the day-by-day card (HTML), from monday.day_line."""
    fields = "".join(f'<li><span class="n ch-note">{ui.esc(name)}</span> {ui.esc(value)}</li>' for name, value in item["fields"])
    return (
        f"<details><summary><b>{ui.esc(item['company'])}</b> · {ui.esc(item['said'])}</summary>"
        f'<div class="ch-row"><p class="ch-note">{ui.esc(item["source"])}</p><ul class="ch-facts">{fields}</ul></div></details>'
    )


def _fresh_card(rows: list[dict], review: str, info: dict, whose: str, label: str | None = None) -> None:
    """Records that came from files added on the Open data page, company by company, and what is different
    because of them. Both sides of each comparison are the rules' own answers on this review date: the
    list before any file was added, and the list now. With no file added, nothing is shown.
    label: only the records of that one data set."""
    if not info.get("fresh") and not info.get("from_files"):
        return
    before = book.before_files(review)
    items = book.fresh_for(info, rows, review, before)
    if label:
        items = [item for item in items if label in item["labels"]]
    if not items:
        return
    names = list(dict.fromkeys(name for item in items for name in item["labels"]))
    title, since = _fresh_words(names)
    moved = [item for item in items if item["new"] or item["changed"]]
    lines = "".join(f"<li>{_fresh_line(item, review)}</li>" for item in sorted(items, key=lambda item: (not (item["new"] or item["changed"]), -(item["row"]["priority_score"] or 0))))
    count = f"{len(items)} of {whose}" if whose else f"{len(items)} {'company' if len(items) == 1 else 'companies'}"
    then = book.before_date(review)
    if before and then == review:
        compared = (
            f", and {len(moved)} of them {'is' if len(moved) == 1 else 'are'} different from before. "
            f"Each line compares the company with the list {since}, as of {ui.esc(ui.long_date(review))}."
        )
    elif before:
        # the review date moved past the demonstration's last date, so the two sides are on two dates
        compared = (
            f", and {len(moved)} of them {'is' if len(moved) == 1 else 'are'} different from before. "
            f"Each line compares the company now, as of {ui.esc(ui.long_date(review))}, with the list {since}, as of {ui.esc(ui.long_date(then))}."
        )
        alone = book.time_alone(info, rows, before)
        if alone:
            n = len(alone)
            compared += (
                f" The review date moved, so time passed for every company: {n} more {'company is' if n == 1 else 'companies are'} "
                f"different with no new record ({ui.esc(_name_list([item['row']['account_name'] for item in alone]))})."
            )
    else:
        # the demonstration database is missing or from an older version, so there is nothing to compare with
        compared = ". What they changed cannot be shown until the demonstration list is built again (bash start.sh)."
    said = f"<b>{ui.esc(book.moved_line(info))}</b> " if book.moved_line(info) else ""
    _html(
        f'<div class="ch-card ch-files"><h3>{title}</h3>'
        f'<p class="ch-note" style="margin:0 0 8px">{said}From {ui.esc(_name_list(names))}. They reach {count}{compared}</p>'
        f'<ul class="ch-facts">{lines}</ul></div>'
    )


_fresh_words = today.fresh_words


def _fresh_line(item: dict, review: str, named: bool = True) -> str:
    """One company's records from the added files and what is different because of them (HTML), from today.fresh_line."""
    name = f"<b>{ui.esc(item['row']['account_name'])}</b><br>" if named else ""
    return name + ui.esc(today.fresh_line(item, review))


def _monday_card(row: dict, dark: bool, colour: str = "") -> str:
    """One company on the briefing: the step, who, and why, in the words the playbook wrote."""
    who = ui.esc(row["who"] or "Not named")
    channel = f" · {ui.esc(row['channel'])}" if row["channel"] and row["channel"] != "None" else ""
    step = ui.esc(row["title"] or "No action was chosen.")
    why = ui.esc(row["reason"] or "")
    if dark:
        return (
            f'<div class="ch-hero"><div><p class="label">{ui.esc(row["account_name"]).upper()} · {ui.esc(row["label"])} · {ui.esc(row["confidence"])} confidence</p>'
            f'<p class="action">{step}</p><p class="who"><b>{who}</b>{channel}</p></div><p class="why">{why}</p></div>'
        )
    chips = "".join([ui.stage_chip(row["stage"], row["label"]), ui.trend_chip(row["trend"]), ui.confidence_chip(row["confidence"])])
    return (
        f'<div class="ch-card ch-ask ch-kinded" style="border-left-color:{colour or "#a6650f"}"><div class="ch-head" style="margin:0 0 6px"><h3 style="margin:0;font-size:18px">{ui.esc(row["account_name"])}</h3>'
        f'<div class="ch-chips">{chips}</div></div>'
        f'<p><b>{step}</b> <span class="ch-note">{who}{channel}</span></p><p class="ch-note" style="font-size:14px;margin:0">{why}</p></div>'
    )


def _moved_line(row: dict, old: dict) -> str:
    return f"<b>{ui.esc(row['account_name'])}</b> {ui.esc(monday.moved_text(row, old))}"


# ----------------------------------------------------------------------------- Pipeline


def _pipeline(conn, review: str, info: dict, user: dict) -> None:
    """The Pipeline table from pipeline.table, the function the React page reads: the same lines in the same order.
    Each box keeps its value under its key, so the lines are narrowed in that function before they are drawn."""
    state = st.session_state
    found = pipeline.table(
        conn,
        review,
        user,
        info,
        query=state.get("pipeline_query", ""),
        act_now=state.get("pipeline_act_now", False),
        only_files=state.get("pipeline_files", False),
        owner=state.get("owner_filter", pipeline.EVERYONE),
    )
    if found.get("empty"):
        st.info(found["empty"])
        return
    st.subheader(found["title"])
    _html(ui.stage_bar({stage["stage"]: stage["n"] for stage in found["stages"]}, _labels()))
    left, mid, right = st.columns([3, 1.3, 1.6])
    left.text_input(found["search"]["label"], key="pipeline_query", placeholder=found["search"]["placeholder"])
    mid.toggle(found["act_now"]["label"], key="pipeline_act_now")
    if found["files"]:
        right.toggle(found["files"]["label"], key="pipeline_files")
    if found["owner"]:
        st.selectbox(found["owner"]["label"], found["owner"]["options"], key="owner_filter")
    if found["none"]:
        st.info(found["none"])
        return
    columns = found["columns"]
    # the headings once, on the same grid as the rows under them (as wide as a row without its Open button)
    _html(
        f'<div class="ch-pwrap ch-pheadw"><div class="ch-prow ch-phead c{len(columns)}">'
        + "".join(f'<span class="c"{f" title={chr(34)}{ui.esc(found["help"][name])}{chr(34)}" if name in found["help"] else ""}>{ui.esc(name)}</span>' for name in columns)
        + "</div></div>"
    )
    for line in found["rows"]:
        cells = _pipeline_cells(line)
        name = line["cells"]["Company"]
        card, button = st.columns(ROW, vertical_alignment="center")
        with card:
            _html(
                f'<div class="ch-rowc ch-pwrap"><div class="ch-card ch-prow c{len(columns)}">'
                + "".join(f'<span class="c{" wide" if column == "Next step" else ""}" data-l="{ui.esc(column)}">{cells[column]}</span>' for column in columns)
                + "</div></div>"
            )
        button.button("Open", key=f"pipeline-open-{line['id']}", on_click=_open_company, args=(name,), help=f"Open {name}", use_container_width=True)
    st.caption(found["shown"])


NO_OWNER = pipeline.NO_OWNER
OPEN_STAGES = monday.OPEN_STAGES
# The Pipeline table: these columns for everyone who sees it, in this order. Every one is on the page at once.
PIPELINE_COLUMNS = pipeline.COLUMNS
PIPELINE_HELP = pipeline.HELP


def _pipeline_cells(line: dict) -> dict[str, str]:
    """One company's line of the Pipeline table (pipeline.cells) as HTML: the words escaped, the marks drawn."""
    words = {name: ui.esc(text) for name, text in line["cells"].items()}
    return words | {
        "Company": f'<b class="name">{words["Company"]}</b>',
        "Stage": f'<i class="dot" style="background:{line["stage_colour"]}"></i>{words["Stage"]}',
        "Attention points": f'<span class="pts"><b>{words["Attention points"]}</b><span class="bar"><i style="width:{line["share"]}%"></i></span></span>',
        "Trend": f'<span class="t {line["trend_look"]}">{words["Trend"]}</span>',
        "Attention": f'<span class="a {line["attention_look"]}">{words["Attention"]}</span>',
    }


# ----------------------------------------------------------------------------- Account


def _account(conn, review: str, info: dict, user: dict) -> None:
    rows = access.visible(user, pipeline_rows(conn, review))
    names = [row["account_name"] for row in rows]
    if not names:
        st.info("No companies on this review date." if access.scope(user) == "all" else "No company on the list names you as its owner on this date.")
        return
    if st.session_state.get("account") not in names:
        st.session_state["account"] = "ABC Corp" if "ABC Corp" in names else names[0]
    head, pick = st.columns([3, 1.2], vertical_alignment="center")
    with pick:
        name = st.selectbox("Company", names, key="account", label_visibility="collapsed")
    row = next(item for item in rows if item["account_name"] == name)
    account_id = row["account_id"]
    chips = [
        ui.stage_chip(row["stage"], row["label"]),
        ui.trend_chip(row["trend"]),
        ui.confidence_chip(row["confidence"]),
        ui.attention_chip(row["attention"]),
    ]
    tone = account_tones(conn, review).get(account_id)
    if ui.tone_chip(tone):
        chips.append(ui.tone_chip(tone))
    if not row["on_target_list"]:
        chips.append('<span class="ch-chip outline">Not on the original target list</span>')
    from dashboard import write_back

    from_files = (info.get("from_files") or {}).get(account_id)
    joined = (info.get("joined") or {}).get(account_id) or []
    if from_files:
        chips.append(f'<span class="ch-chip files">From your files: {ui.esc(from_files)}</span>')
    elif [name for name in joined if name != write_back.label()]:
        chips.append('<span class="ch-chip files">Records from your files</span>')
    elif joined:
        chips.append('<span class="ch-chip files">A note written here</span>')
    if access.scope(user) == "all":
        chips.append(f'<span class="ch-chip outline">Account leader: {ui.esc(row["owner"] or NO_OWNER)}</span>')
    with head:
        _html(f'<div class="ch-head"><h2>{ui.esc(name)}</h2><div class="ch-chips">{"".join(chips)}</div></div>')
    if row["land_expand_note"]:
        _note(row["land_expand_note"])
    # On the last review date only: records dated after it are on file but nothing on this page counts them.
    newer = newer_records(conn, account_id) if review == reviews(conn)[-1] else 0
    if newer:
        _html(
            '<div class="ch-card ch-ask"><h3>Newer records are on file</h3><p>'
            + ui.esc(
                f"{newer} {'record is' if newer == 1 else 'records are'} dated after {ui.long_date(review)}, the last review date. "
                f"{'It is' if newer == 1 else 'They are'} not counted on this page, so the stage and the next step below may be out of date. "
                "Read the newer records before you act."
            )
            + "</p></div>"
        )

    # 1. the next step
    who = ui.esc(row["who"] or "Not named")
    channel = f" · {ui.esc(row['channel'])}" if row["channel"] and row["channel"] != "None" else ""
    _html(
        '<div class="ch-hero"><div><p class="label">NEXT STEP</p>'
        f'<p class="action">{ui.esc(row["title"] or "No action was chosen.")}</p>'
        f'<p class="who"><b>{who}</b>{channel}</p></div>'
        f'<p class="why">{ui.esc(row["reason"] or "")}</p></div>'
    )

    # 2. three actions, side by side; the one that is pressed opens under the row
    written = write_back.notes_on(conn, account_id, review)
    _actions(conn, row, review, user, written)

    # 3. what to confirm before the call: three at most, the rest one press away
    said = statements(conn, account_id, review)
    questions = list(dict.fromkeys(ui.plain(item["text"]) for item in said if item["kind"] == "UNKNOWN"))
    # A signed or lost company has no call to prepare. Its open questions stay under "For the team".
    if questions and row["stage"] not in CLOSED_STAGES:
        items = "".join(f"<li>{ui.esc(q)}</li>" for q in questions[:QUESTIONS_SHOWN])
        rest = questions[QUESTIONS_SHOWN:]
        more = f'<details class="ch-more"><summary>{len(rest)} more</summary><ul>{"".join(f"<li>{ui.esc(q)}</li>" for q in rest)}</ul></details>' if rest else ""
        _html(f'<div class="ch-card ch-ask"><h3>Questions to confirm before you call</h3><ul>{items}</ul>{more}</div>')

    # 4. everything else is the proof: folded, one tab at a time. Nothing in it is needed to act.
    draft = ai_draft(conn, account_id, review)
    chain = trace(conn, account_id, review)
    known = [ui.plain(item["text"]) for item in said if item["kind"] == "KNOWN"]
    inferred = [ui.plain(item["text"]) for item in said if item["kind"] == "INFERRED"]
    detail = loads(row.get("priority_json"))
    with st.expander(PROOF):
        # what the files added on Open data hold for this company, and what is different because of them
        # (a company whose only new record is a note written on this page says so under Write back)
        for item in book.fresh_for(info, [row], review, book.before_files(review)) if info.get("fresh") or info.get("from_files") else []:
            if not [name for name in item["labels"] if name != write_back.label()]:
                continue
            then = book.before_date(review)
            on_day = f", as of {ui.esc(ui.long_date(then))}" if then != review else ""
            compared = f" Compared with the list {_fresh_words(item['labels'])[1]}{on_day}." if item["before"] is not None else ""
            _html(
                f'<p class="ch-note" style="margin:0 0 12px"><b>From the files that were added</b> ({ui.esc(_name_list(item["labels"]))}). '
                f"{_fresh_line(item, review, named=False)}{compared}</p>"
            )
        time_line, people, tone_tab, priority, how, history, facts, team = st.tabs(PROOF_TABS)
        with time_line:
            chart = ui.company_chart(signals_for(conn, account_id, review), stage_history(conn, account_id, review), review, _labels(), written=written)
            _html(f'<div class="ch-card"><h3>The record on a time line</h3>{chart}</div>' if chart else '<p class="ch-note">No dated record on or before this review date.</p>')
        with people:
            _people(conn, account_id, review)
        with tone_tab:
            # the tone of recent messages: a reading of the words, never evidence
            if not _tone_card(conn, account_id, review, tone):
                _html('<p class="ch-note">Too little text to read a tone.</p>')
        with priority:
            left, right = st.columns([1.15, 1])
            with left:
                comps = detail.get("components") or []
                top = max([abs(int(item.get("points") or 0)) for item in comps] + [1])
                lines = []
                for item in comps:
                    points = int(item.get("points") or 0)
                    sign = "+" if points > 0 else ""
                    lines.append(
                        f'<li><span class="pts{" neg" if points < 0 else ""}">{sign}{points}</span>'
                        f'<span>{ui.esc(item.get("text"))}<span class="bar"><i style="width:{round(abs(points) / top * 100)}%{";background:#b4432f" if points < 0 else ""}"></i></span></span></li>'
                    )
                score = row["priority_score"] if row["priority_score"] is not None else "—"
                _html(
                    '<div class="ch-card"><h3>Why this priority</h3>'
                    f'<p class="ch-score"><b>{ui.esc(score)}</b><span>attention points · {ui.esc(row["priority_band"] or "Not scored")}</span></p>'
                    f'<ul class="ch-comp">{"".join(lines)}</ul></div>'
                )
            with right:
                _html(f'<div class="ch-card"><h3>Profile: {ui.esc(row["icp_fit"] or "Profile not read")}</h3>' + _windows(conn, account_id, review) + "</div>")
                st.markdown("**Profile details**")
                if detail.get("icp_text"):
                    _say(ui.plain(detail["icp_text"]))
                for item in detail.get("profile") or []:
                    mark = "✓" if item.get("result") == "met" else "–"
                    _say(f"{mark} {item.get('text')}")
                _note(COPY["icp_keep"])
        with how:
            # the AI's explanation of the step, when one was written and passed the check
            if draft.get("status") == "draft":
                reasons = "".join(f"<li>{ui.esc(item.get('text'))}</li>" for item in draft.get("reasons") or [])
                _html(
                    '<div class="ch-card ch-ai"><h3>Why this step, in plain words</h3>'
                    f'<p class="label">{ui.esc(draft.get("label") or "Draft: needs the account owner’s approval.")}</p>'
                    f'<p>{ui.esc(draft.get("summary"))}</p>' + (f"<ul>{reasons}</ul>" if reasons else "") + "</div>"
                )
            elif draft.get("status") == "rejected":
                _note(f"An AI explanation was written but is not shown: it failed the fact check ({draft.get('problems')}). The playbook step above stands.")
            if chain:
                st.markdown("**How we got here: each decision and the records behind it**")
                _html(_trace_html(chain))
            elif draft.get("status") not in ("draft", "rejected"):
                _html('<p class="ch-note">No decision is recorded for this date.</p>')
        with history:
            _history(conn, account_id, review, {note["record_id"] for note in written})
        with facts:
            st.markdown(f"**On the record: {len(known)} facts**")
            _html(_facts(known))
            _note(COPY["notes_caveat"])
            st.markdown(f"**Inferred by the rules: {len(inferred)} conclusions**")
            _html(_facts(inferred))
        with team:
            _team(row, chain, draft, said)


QUESTIONS_SHOWN = 3
PROOF = "Background and proof"
PROOF_TABS = ["Time line", "People", "Tone", "Priority and profile", "How we got here", "Full history", "Facts", "For the team"]
ACTIONS = account_view.ACTIONS


def _panel(key: str, name: str | None) -> None:
    """Open one of the three actions for the company and date that are showing, or close it."""
    st.session_state["account_panel"] = {"key": key, "panel": name}


def _actions(conn, row: dict, review: str, user: dict, written: list[dict]) -> None:
    """Three large buttons in one row: prepare the call, ask, write back. One opens at a time, full width,
    under the row. Which of them a person has is decided where it always was (ask.may_ask, write_back.may_write)."""
    from dashboard import ask, write_back

    key = f"{row['account_id']}|{review}"
    state = st.session_state.get("account_panel") or {}
    panel = state.get("panel") if state.get("key") == key else None
    options = ["call"]
    if ask.may_ask(user, row):
        options.append("ask")
    if write_back.may_write(user, row):
        options.append("write")
    elif written:
        options.append("notes")
    for column, name in zip(st.columns(len(options)), options, strict=True):
        column.button(
            ACTIONS[name],
            key=f"act_{name}",
            type="primary" if panel == name else "secondary",
            use_container_width=True,
            on_click=_panel,
            args=(key, None if panel == name else name),
        )
    if panel == "call":
        _prepare_call(conn, row, review, user)
    elif panel == "ask" and "ask" in options:
        with st.container(border=True):
            _ask(conn, row, review, user)
    elif panel in ("write", "notes") and panel in options:
        with st.container(border=True):
            _write_back(conn, row, review, user, written)


def _prepare_call(conn, row: dict, review: str, user: dict) -> None:
    """The call sheet for the company that is open: one page to print or download. No model is called and nothing is decided."""
    from dashboard import call_sheet

    sheet = call_sheet.build(conn, row, review, prepared_for=user.get("name") or "")
    save, words = st.columns([1.6, 5])
    save.download_button(
        "Download the call sheet",
        data=sheet.encode("utf-8"),
        file_name=call_sheet.file_name(row["account_name"], review),
        mime="text/html",
        key="call_sheet_download",
        use_container_width=True,
    )
    with words:
        _note("One page with what this page shows on this date. Print it from inside the sheet, or download it.")
    components.html(sheet, height=1210, scrolling=True)


def _ask_next(text: str) -> None:
    """An offered question was pressed: it is asked on the next run, before the page is drawn."""
    st.session_state["ask_pending"] = text


def _ask_send(text: str) -> None:
    """The button with the cost on it was pressed: that press is the person's yes, and this one question is sent."""
    st.session_state["ask_pending"] = text
    st.session_state["ask_send"] = True


def _ask(conn, row: dict, review: str, user: dict) -> None:
    """A question about the company that is open, answered by the chosen model from this company's record
    only (dashboard/ask.py). The model explains; the rules have already decided the stage and the next step.
    A new question is sent only after the person ticks the box that shows the cost. A question answered
    before shows its saved answer with no call. One starter question is offered; the others follow an answer."""
    from dashboard import ask

    if not ask.may_ask(user, row):
        return
    account_id = row["account_id"]
    result = st.session_state.get("ask_result")
    if result and (result.get("account_id") != account_id or result.get("review") != review):
        st.session_state.pop("ask_result", None)
        result = None
    pending = st.session_state.pop("ask_pending", None)
    yes_now = bool(st.session_state.pop("ask_send", False))  # one press on the button that shows the cost
    ready = ask.state()
    cost = ask.estimate(conn, account_id, review)
    _note(f"Answers come only from this company's record as of {ui.long_date(review)}. Names are replaced before anything is sent.")
    if ready["ready"]:
        agree = st.checkbox(
            f"Send new questions (about ${cost['cost']:.3f} each)",
            key="ask_agree",
            help=f"A new question sends this record, with the names replaced, to {ready['model']}. A saved answer is shown with no call and no cost.",
        )
    else:
        agree = False
        st.caption(_md(f"Only saved answers show on this computer. {_ask_saved_hint(conn, account_id, review)}"), unsafe_allow_html=True, help=f"A new question cannot be sent: {ready['why']}.")
    with st.form("ask_form", border=False):
        box, send = st.columns([6, 1])
        typed = box.text_input(
            "Your question",
            key="ask_question",
            max_chars=int(ask.settings().get("max_question_chars") or 300),
            placeholder=f"What are we doing with {row['account_name']}?",
            label_visibility="collapsed",
        )
        pressed = send.form_submit_button("Ask", type="primary", use_container_width=True)
    asked = typed if pressed else (pending or "")
    if pressed or asked:
        try:
            with st.spinner("Reading the record…"):
                result = ask.ask(conn, account_id, review, asked, allow_live=agree or (yes_now and ready["ready"]))
        except ask.AskError as exc:
            st.error(str(exc))
            result = None
        else:
            st.session_state["ask_result"] = result
    offered = ask.rehearsed(row["account_name"])
    if not result:
        # before the first answer: one question to start with
        for text in offered[:1]:
            st.button(text, key="ask_offered_0", on_click=_ask_next, args=(text,), use_container_width=True)
        return
    waiting = result["status"] == "unavailable"
    _ask_result(result, row, review, hint="" if ready["ready"] or not waiting else "A new answer needs the key on this computer.")
    if waiting and ready["ready"]:
        # no saved answer fits the record as it is now: one press sends this question, and the press is the yes to its cost
        again = "Answer again from the new records" if result.get("changed") else "Send this question"
        st.button(f"{again} (about ${cost['cost']:.3f})", key="ask_send_now", type="primary", on_click=_ask_send, args=(result["question"],))
    # after an answer: the other offered questions, as what to ask next

    def same(text: str) -> str:
        return " ".join((text or "").lower().split()).rstrip("?")

    follow = [text for text in offered if same(text) != same(result["question"])]
    if follow:
        st.caption("Ask next")
        per_row = 3 if len(follow) == 3 else 2  # full rows: three side by side, or two and two
        for start in range(0, len(follow), per_row):
            for column, text in zip(st.columns(per_row), follow[start : start + per_row], strict=False):
                column.button(text, key=f"ask_offered_{offered.index(text)}", use_container_width=True, on_click=_ask_next, args=(text,))


def _ask_saved_hint(conn, account_id: str, review: str) -> str:
    """Where a saved answer can be seen, when this computer cannot ask a new question: the company and the
    review date of each answer that came with the tool or was saved here."""
    from dashboard import ask

    saved = ask.saved_for()
    if not saved:
        return "No answer is saved yet."
    names = {row["account_id"]: row["account_name"] for row in conn.execute("SELECT account_id, account_name FROM accounts")}
    if any(item["account_id"] == account_id and item["review"] == review for item in saved):
        return "A saved answer is here for this company on this date: press the question below."
    where = [f"{names.get(item['account_id'], item['account_id'])} as of {ui.long_date(item['review'])}" for item in saved]
    return f"Saved answers need no key. There is one for {_name_list(where, limit=4)}."


def _cited(item: dict, row: dict) -> tuple[str, str]:
    """One thing an answer rests on, twice: a short line for the list of sources, and the whole of it for
    the small box that opens from the number beside a sentence."""
    if item["kind"] == "record":
        where = f"{item['file']}, row {item['row']}" if item["row"] else item["file"]
        ref = f" ({item['reference']})" if item["reference"] else ""
        fields = "".join(f"<li><span class='n'>{ui.esc(name)}</span> {ui.esc(value)}</li>" for name, value in item["fields"].items())
        extra = " · ".join(part for part in (item["assertion"], item["method"], f"received {ui.long_date(item['received'])}" if item["received"] else "") if part)
        line = f"<b>{ui.esc(ui.long_date(item['when']))}</b> · {ui.esc(item['label'])} · {ui.esc(where)}{ui.esc(ref)} · {ui.esc(item['basis'])}"
        return line, f'<p>{line}</p><p class="ch-note">{ui.esc(item["summary"])} {ui.esc(extra)}</p><ul class="ch-facts">{fields}</ul>'
    if item["kind"] == "question":
        line = f"An open question on this page: {ui.esc(item['text'])}"
    elif item["kind"] == "state":
        line = f"What the rules say on this date: {ui.esc(item['text'])}"
    else:
        line = f"The next step the rules chose: {ui.esc(row['title'] or item['text'])}"
    return line, f"<p>{line}</p>"


def _ask_result(result: dict, row: dict, review: str, hint: str = "") -> None:
    """The answer. The number beside a sentence opens what that sentence rests on; one tag says it is a draft;
    everything else about the answer (where it came from, each source) is folded under Sources."""
    from dashboard import ask

    words = ask.settings()["words"]
    head = f'<p class="label">You asked: “{ui.esc(result["question"])}”</p>'
    status = result["status"]
    if status == "unavailable":
        more = f'<p class="ch-note">{ui.esc(hint)}</p>' if hint else ""
        _html(f'<div class="ch-card ch-ai">{head}<p>{ui.esc(result["why"])}</p>{more}</div>')
        return
    if status != "answered":
        why = (
            "Nothing in the record answers this."
            if status == "cannot"
            else "An answer was written, but it did not pass the fact check, so it is not shown: " + "; ".join(result["problems"][:4]) + "."
        )
        _html(f'<div class="ch-card ch-ai">{head}<p><b>{ui.esc(words["cannot"])}</b></p><p class="ch-note">{ui.esc(why)}</p></div>')
        return
    numbers = {item["id"]: item["n"] for item in result["cited"]}
    shown = {item["id"]: _cited(item, row) for item in result["cited"]}
    lines = "".join(
        f'<div class="ch-sent">{ui.esc(_long_dates(item["text"]))} <span class="ch-cites">'
        + "".join(
            f'<details class="ch-cite" name="ch-cite"><summary title="Open the record behind this sentence">{numbers[source]}</summary><div class="ch-pop">{shown[source][1]}</div></details>'
            for source in sorted(item["sources"], key=lambda source: numbers[source])
        )
        + "</span></div>"
        for item in result["sentences"]
    )
    if result["saved"]:
        made = f"{words['saved']}: written by {result.get('model') or 'the AI'}" + (f" on {ui.long_date(result['created_at'][:10])}" if result.get("created_at") else "") + ". No call was made now."
    else:
        made = f"Written by {result.get('model') or 'the AI'} just now, for about ${result['cost']:.4f}. It is saved: the same question on the same record will not be sent again."
    sources = "".join(f"<li>{shown[item['id']][0]}</li>" for item in result["cited"])
    _html(
        f'<div class="ch-card ch-ai">{head}{lines}'
        f'<p class="ch-drafted"><span class="ch-tag ai">{ui.esc(words.get("tag") or "Draft")}</span></p>'
        f'<details class="ch-srcs"><summary>Sources ({len(result["cited"])})</summary>'
        f'<p class="ch-note">{ui.esc(words["label"])} {ui.esc(made)}</p><ol class="ch-sources">{sources}</ol>'
        '<p class="ch-note">Traced is not the same as verified: a note written at the firm can still be wrong.</p></details></div>'
    )


NO_OUTCOME = "No outcome to add"


def _write_back(conn, row: dict, review: str, user: dict, notes: list[dict]) -> None:
    """After the call: the person types what happened. The note is saved as a note written at the firm and
    read by the same rules as every other note. The page then says what changed and what did not.
    Nothing is decided here: every answer shown is the rules' own, before and after."""
    from dashboard import write_back

    account_id = row["account_id"]
    dates = reviews(conn)
    result = st.session_state.get("write_back_result")
    if result and (result.get("account_id") != account_id or result.get("review") != review):
        # another company or another date is open: what was said about the last note is put away
        st.session_state.pop("write_back_result", None)
        result = None
    may = write_back.may_write(user, row)
    if not may and not notes and not result:
        return
    span = write_back.window(dates, review)
    if result:
        _write_back_result(conn, row, review, result, notes)
    if may and span:
        turn = st.session_state.get("write_back_turn", 0)  # a new number after each saved note gives an empty form
        # Plain widgets, not a form. Both were tried in a real browser (November 15, 2026). A person's press
        # (20 ms or longer) saves the note either way. A press with no time between down and up, which only a
        # script makes, is lost here and the words stay in the box; in a form it sends the note without the
        # words just typed. Plain widgets never save a note without its words.
        with st.container():
            text = st.text_area(
                "What happened on the call?",
                key=f"write_back_text_{turn}",
                height=170,
                max_chars=int(write_back.settings().get("max_chars") or 1200),
                placeholder="For example: Walked the General Counsel through the terms. Legal has no more comments.",
            )
            left, right = st.columns([1, 2])
            day = left.date_input(
                "Date of the call",
                value=date.fromisoformat(span[1]),
                min_value=date.fromisoformat(span[0]),
                max_value=date.fromisoformat(span[1]),
                key=f"write_back_day_{turn}",
                format="YYYY-MM-DD",
            )
            outcome = right.selectbox(
                "Outcome, in words the rules know (optional)",
                [NO_OUTCOME, *write_back.outcomes()],
                key=f"write_back_outcome_{turn}",
                help="The sentence you pick is added to the end of your note. The rules read it like any other note.",
            )
            _note(f"Your note is read by the same rules as every other record. Date it on or before {ui.long_date(span[1])}.")
            pressed = st.button("Save the note", type="primary", key=f"write_back_save_{turn}")
        if pressed:
            try:
                with st.spinner("Saving your note and building the list again…"):
                    saved = write_back.save(conn, user, row, dates, review, text, day.isoformat(), "" if outcome == NO_OUTCOME else outcome)
            except write_back.WriteBackError as exc:
                st.error(str(exc))
            else:
                st.session_state["write_back_result"] = saved
                st.session_state["write_back_turn"] = turn + 1
                st.rerun()
    elif may:
        _note(f"Notes are written on the last review date, {ui.long_date(dates[-1])}. Choose it in the sidebar to write one.")
    if notes:
        st.markdown("**Notes written at the firm on this company**")
    for note in notes:
        words, press = st.columns([6, 1.1])
        read_as = " ".join(write_back.reading_lines(note))
        with words:
            _html(
                f'<p style="margin:0 0 2px"><span class="ch-note">{ui.esc(ui.long_date(note["day"]))} · written at the firm by {ui.esc(note["author"] or "a person not named")}</span><br>'
                f'“{ui.esc(note["body"])}”</p><p class="ch-note" style="margin:0 0 10px">{ui.esc(read_as)}</p>'
            )
        if may and note["author"] == user.get("name") and press.button("Delete", key=f"write_back_delete_{note['note_id']}", help="Take this note back. The list is built again without it."):
            try:
                with st.spinner("Deleting your note and building the list again…"):
                    gone = write_back.delete(conn, user, note["note_id"], review)
            except write_back.WriteBackError as exc:
                st.error(str(exc))
            else:
                st.session_state["write_back_result"] = gone
                st.rerun()


def _write_back_result(conn, row: dict, review: str, result: dict, notes: list[dict]) -> None:
    """What the rules answered for this company before the note was saved or deleted, and what they answer now."""
    from dashboard import write_back

    before = result.get("before") or {}
    after = write_back.snapshot(conn, row["account_id"], review)
    saved = result.get("kind") == "saved"
    items = write_back.changes(before, after) if before else []
    changed = [item for item in items if item["changed"]]

    def shown(value) -> str:
        # a step is written as a sentence; its full stop is dropped so the line ends once
        return ui.esc(str(value if value not in (None, "") else "Not named").rstrip("."))

    lines = "".join(
        f'<li><b>{ui.esc(item["what"])}</b>: was {shown(item["was"])}, now <b>{shown(item["now"])}</b>.</li>'
        if item["changed"]
        else f'<li><b>{ui.esc(item["what"])}</b>: {shown(item["now"])}. <span class="n">The same as before.</span></li>'
        for item in items
    )
    extra = []
    if saved:
        mine = next((note for note in notes if note["note_id"] == result.get("note_id")), None)
        if mine:
            extra.append("<p><b>What the rules read in your note.</b> " + ui.esc(" ".join(write_back.reading_lines(mine))) + "</p>")
    new_checks = [text for text in after.get("checks") or [] if text not in (before.get("checks") or [])]
    old_checks = [text for text in before.get("checks") or [] if text not in (after.get("checks") or [])]
    if new_checks:
        extra.append("<p><b>Why the confidence is what it is now.</b> " + ui.esc(" ".join(new_checks)) + "</p>")
    if old_checks:
        extra.append("<p><b>No longer said about the confidence.</b> " + ui.esc(" ".join(old_checks)) + "</p>")
    answered = [text for text in before.get("questions") or [] if text not in (after.get("questions") or [])]
    asked = [text for text in after.get("questions") or [] if text not in (before.get("questions") or [])]
    if answered:
        extra.append("<p><b>No longer an open question.</b> " + ui.esc(" ".join(answered)) + "</p>")
    if asked:
        extra.append("<p><b>A new open question.</b> " + ui.esc(" ".join(asked)) + "</p>")
    head = "Your note was saved, and the list was built again." if saved else "Your note was deleted, and the list was built again without it."
    if not items:
        count = ""
    elif changed:
        count = f" {len(changed)} of {len(items)} answers changed. The written rules decided each one."
    else:
        count = " Nothing the rules decide changed."
    _html(
        f'<div class="ch-card ch-written"><h3>{head}</h3><p>{ui.esc(count.strip())}</p>'
        f'<ul class="ch-facts">{lines}</ul>{"".join(extra)}</div>'
    )


def _tone_card(conn, account_id: str, review: str, tone: dict | None) -> bool:
    """The tone of recent messages, with every text that was read. False when there was too little to read."""
    from calder_abm.config_loader import load_all

    rules = load_all()["tone"]
    if not tone or not tone["readings"]:
        return False
    texts = tone_texts(conn, account_id, review, int(rules["window_days"]))
    if tone["basis"] == "client":
        texts = [text for text in texts if text["source"] == "client_reply"] + [text for text in texts if text["source"] != "client_reply"]
    lines = "".join(ui.tone_line(text, rules["labels"]) for text in texts[:3])
    _html(
        '<div class="ch-card ch-tone"><h3>Tone of recent messages</h3>'
        f'<p>{ui.esc(tone["summary"])}</p><ul>{lines}</ul>'
        f'<p class="ch-note" style="margin-top:8px">{ui.esc(rules["labels"]["caveat"])}</p></div>'
    )
    if len(texts) > 3:
        st.markdown(f"**All {len(texts)} texts read for the tone**")
        _html(f'<div class="ch-tone"><ul>{"".join(ui.tone_line(text, rules["labels"]) for text in texts)}</ul></div>')
    return True


def _windows(conn, account_id: str, review: str) -> str:
    measures = measurements(conn, account_id, review)
    if not measures:
        return ""
    lines = "".join(f'<p class="ch-note" style="margin:6px 0 0">{ui.esc(m["summary"])}</p>' for m in measures)
    return f'<p style="margin:10px 0 0;font-weight:600;font-size:14px">Activity</p>{lines}'


def _people(conn, account_id: str, review: str) -> None:
    people = contacts(conn, account_id, review)
    deciders = [p for p in people if p["decision_maker"]]
    others = [p for p in people if not p["decision_maker"]]

    def line(person) -> str:
        tags = []
        if person["influential"] and not person["seen_by_marketing"]:
            tags.append("not seen by marketing")
        if person["stale"]:
            tags.append("stale contact")
        if person["left_date"]:
            tags.append(f"left {ui.long_date(person['left_date'])}")
        tag = f' <span class="ch-tag warn">{ui.esc(", ".join(tags))}</span>' if tags else ""
        return f"<li><b>{ui.esc(person['person_name'])}</b><span>{ui.esc(person['role'] or 'Role not recorded')}</span>{tag}</li>"

    if not people:
        _html('<div class="ch-card"><h3>People</h3><p class="ch-note">No named contacts.</p></div>')
        return
    body = "".join(line(p) for p in deciders) or '<li><span>No decision maker is named on the record.</span></li>'
    _html(f'<div class="ch-card"><h3>Decision makers ({len(deciders)})</h3><ul class="ch-people">{body}</ul></div>')
    if others:
        _html(f'<div class="ch-card"><h3>Other people ({len(others)})</h3><ul class="ch-people">{"".join(line(p) for p in others)}</ul></div>')


def _trace_html(chain: dict) -> str:
    parts = []
    for part in [chain["action"], chain["stage"], chain["trend"], *chain["confidence"]]:
        records = []
        sources = []
        for record in part["records"]:
            tags = []
            if record.get("assertion"):
                tags.append(f'<span class="ch-tag claim">{ui.esc(record["assertion"])}</span>')
            if record["read_by_ai"]:
                tags.append('<span class="ch-tag ai">read by AI, needs review</span>')
            if record["probable"]:
                tags.append('<span class="ch-tag warn">probable match</span>')
            quote = f" “{ui.esc(record['quote'])}”" if record["quote"] else ""
            records.append(
                f'<p class="rec"><span class="when">{ui.esc(ui.short_date(record["occurred_at"]))}</span> · {ui.esc(record["label"])}{quote} '
                f'· <span class="ch-note">{ui.esc(record["basis"])}</span> {" ".join(tags)}</p>'
            )
            ref = f", {ui.esc(record['reference'])}" if record["reference"] else ""
            opp = ""
            if record.get("opportunity_id"):
                opp = f" Opportunity: {ui.esc(record.get('opportunity') or chain.get('opportunity_missing') or '')} ({ui.esc(record['opportunity_id'])})."
            sources.append(
                f"<p>{ui.esc(ui.short_date(record['occurred_at']))}: {ui.esc(record['file'])} row {ui.esc(record['row'])}{ref}. "
                f"Arrived {ui.esc(record['arrived'])}. {ui.esc(record['method'])}.{opp}</p>"
            )
        more = f'<p class="ch-note">{part["more"]} earlier records also support this.</p>' if part["more"] else ""
        empty = f'<p class="ch-note">{ui.esc(part["no_record"])}</p>' if part["no_record"] else ""
        alone = f'<p class="ch-note">{ui.esc(part["not_independent"])}</p>' if part["not_independent"] else ""
        where = f"<details><summary>Where these records came from</summary>{''.join(sources)}</details>" if sources else ""
        rule = f'<p class="rule">Rule: {ui.esc(part["rule_text"])}</p>' if part["rule_text"] else ""
        parts.append(f'<div class="part"><h4>{ui.esc(part["title"])}: {ui.esc(part["value"])}</h4>{rule}{"".join(records)}{empty}{more}{alone}{where}</div>')
    return f'<div class="ch-trace"><p class="ch-note">{ui.esc(chain["lede"])}</p>{"".join(parts)}</div>'


def _history(conn, account_id: str, review: str, written: set | None = None) -> None:
    """written: the record ids of the notes typed on this page. A step read from one is marked so."""
    from calder_abm.opportunity_view import lines_for

    opps = lines_for(conn, account_id, review)
    st.markdown("**Opportunities**")
    if not opps:
        st.info("No opportunity on the file.")
    for opp in opps:
        fee = f"${int(opp['fee']):,}" if opp["fee"] else "fee not recorded"
        _say(f"{opp['name']} — {fee}. {opp['contract_type'] or ''}")
    st.markdown("**Every record, newest first**")
    events = signals_for(conn, account_id, review)
    if not events:
        st.info("Nothing on or before this review date.")
        return
    items = []
    for event in reversed(events):
        tags = (' <span class="ch-tag warn">probable match</span>' if event["match_confidence"] == "probable" else "") + (
            ' <span class="ch-tag ai">read by AI</span>' if event.get("read_by") == "ai" else ""
        ) + (' <span class="ch-tag">from a note written at the firm on this page</span>' if event.get("record_id") in (written or set()) else "")
        items.append(f'<li{" class=ai" if event.get("read_by") == "ai" else ""}><span class="when">{ui.esc(ui.long_date(event["occurred_at"]))}</span>{ui.esc(event["summary"])}{tags}</li>')
    _html(f'<ul class="ch-timeline">{"".join(items)}</ul>')


def _facts(lines: list[str]) -> str:
    if not lines:
        return '<p class="ch-note">None for this date.</p>'
    counted = Counter(lines)
    items = []
    for text in dict.fromkeys(lines):
        n = counted[text]
        extra = f' <span class="n">({n} times)</span>' if n > 1 else ""
        items.append(f"<li>{ui.esc(text)}{extra}</li>")
    return f'<ul class="ch-facts">{"".join(items)}</ul>'


def _team(row: dict, chain: dict, draft: dict, said: list[dict]) -> None:
    lines = [f"Next step: action {row.get('action_id') or 'none'}."]
    if chain:
        lines.append(f"Next step rule: {chain['action']['rule']}. Stage rule: {chain['stage']['rule']}. Trend rule: {chain['trend']['rule']}.")
        lines.append("Confidence rules: " + ", ".join(part["rule"] for part in chain["confidence"]) + ".")
    if draft:
        cited = ", ".join(record["id"] for record in draft.get("records") or []) or "none"
        asked = ", ".join(question["id"] for question in draft.get("open_questions") or []) or "none"
        lines.append(f"AI draft: {draft.get('status')}. Records cited: {cited}. Questions cited: {asked}.")
        if draft.get("problems"):
            lines.append(f"Why it was not shown: {draft['problems']}.")
    for text in lines:
        _say(text)
    _html(_facts([item["text"] for item in said]))


# ----------------------------------------------------------------------------- Overview


def _overview(conn, dates: list[str], review: str) -> None:
    import altair as alt
    import pandas as pd

    rows = pipeline_rows(conn, review)
    measures = {m["measure_key"]: m for m in marketing_measures(conn, review) if m["scope"] == "firm" and m["window_days"] is None}
    goal = COPY["goal"].split(" The figures on this page")[0]
    st.subheader(f"Where the practice stands on {ui.long_date(review)}")
    _note(goal)
    signed = sum(1 for row in rows if row["stage"] == "Signed Agreement")
    act = sum(1 for row in rows if row["attention"] == "Act now")
    a, b, c, d = st.columns(4)
    a.metric("Signed companies", signed, help="Companies at Signed on this date. The goal was 12 signed engagements by May 12, 2026.")
    b.metric("Act now", act, help="Companies where a proposal or a verbal yes is in motion and the evidence is strong enough to act.")
    if "pipeline_value" in measures:
        c.metric("Recorded fees on open pursuits", f"${int(measures['pipeline_value']['value_num'] or 0):,}", help=_md(measures["pipeline_value"]["detail"]))
    if "cycle_days" in measures and measures["cycle_days"]["value_num"]:
        d.metric("Median pursuit, signed companies", f"{int(measures['cycle_days']['value_num'])} days", help=_md(measures["cycle_days"]["value_text"]))

    order = [stage_label(stage) for stage in ui.STAGE_ORDER]
    colors = [ui.STAGE_COLORS[stage] for stage in ui.STAGE_ORDER]
    counts = pd.DataFrame(stage_counts_by_review(conn))
    if not counts.empty:
        counts["Stage"] = counts["stage"].map(stage_label)
        counts["Review"] = counts["review_date"].map(_review_label)
        counts["order"] = counts["stage"].map({stage: i for i, stage in enumerate(ui.STAGE_ORDER)})
        st.markdown("**Companies at each stage on each review date**")
        chart = (
            alt.Chart(counts)
            .mark_bar()
            .encode(
                y=alt.Y("Review:N", sort=[_review_label(d) for d in dates], title=None, axis=alt.Axis(labelLimit=260)),
                x=alt.X("sum(n):Q", title="Companies"),
                color=alt.Color("Stage:N", scale=alt.Scale(domain=order, range=colors), legend=alt.Legend(orient="bottom", columns=5, title=None)),
                order=alt.Order("order:Q"),
                tooltip=["Review", "Stage", alt.Tooltip("n:Q", title="Companies")],
            )
            .properties(height=230)
        )
        st.altair_chart(chart, use_container_width=True)

    left, right = st.columns([1.25, 1])
    with left:
        st.markdown("**Then and now**")
        others = [d for d in dates if d != review] or dates
        earlier = st.selectbox("Compare with", others, index=0, format_func=_review_label)
        before = Counter(row["stage"] for row in pipeline_rows(conn, earlier))
        now = Counter(row["stage"] for row in rows)
        table = []
        for stage in ui.STAGE_ORDER:
            if before.get(stage) or now.get(stage):
                change = now.get(stage, 0) - before.get(stage, 0)
                table.append({"Stage": stage_label(stage), ui.short_date(earlier): before.get(stage, 0), ui.short_date(review): now.get(stage, 0), "Change": f"{change:+d}" if change else "0"})
        st.dataframe(table, use_container_width=True, hide_index=True)
    with right:
        st.markdown("**What each company needs now**")
        att = Counter(row["attention"] for row in rows)
        counted = pd.DataFrame([{"Attention": key, "Companies": att.get(key, 0)} for key in ui.ATTENTION_ORDER])
        bars = (
            alt.Chart(counted)
            .mark_bar(color="#1e4a6e", cornerRadiusEnd=2)
            .encode(
                y=alt.Y("Attention:N", sort=ui.ATTENTION_ORDER, title=None),
                x=alt.X("Companies:Q", title="Companies", scale=alt.Scale(domain=[0, max(counted["Companies"].max() * 1.12, 1)])),
                tooltip=["Attention", "Companies"],
            )
            .properties(height=230)
        )
        text = bars.mark_text(align="left", dx=4, color="#1a2230").encode(text="Companies:Q")
        st.altair_chart(bars + text, use_container_width=True)
    left, right = st.columns([1.25, 1])
    with left:
        st.markdown("**Account leaders**")
        tones = account_tones(conn, review)
        by_owner: dict[str, list[dict]] = {}
        for row in rows:
            by_owner.setdefault(row["owner"] or NO_OWNER, []).append(row)
        st.dataframe(
            [
                {
                    "Account leader": owner,
                    "Companies": len(items),
                    "Act now": sum(1 for row in items if row["attention"] == "Act now"),
                    "Tone cooling": sum(1 for row in items if (tones.get(row["account_id"]) or {}).get("direction") == "Cooling"),
                    "Open pursuits": sum(1 for row in items if row["stage"] in OPEN_STAGES),
                    "Signed": sum(1 for row in items if row["stage"] == "Signed Agreement"),
                }
                for owner, items in sorted(by_owner.items(), key=lambda pair: (pair[0] == NO_OWNER, pair[0]))
            ],
            use_container_width=True,
            hide_index=True,
        )
        _note(
            "To see one leader's companies, open Pipeline and choose the account leader. "
            "Tone cooling counts companies whose newest message reads less positive than the ones before; it is a reading of words, not evidence."
        )
    with right:
        st.markdown("**Marketing programs: the verdicts**")
        programs = sorted(marketing(conn, review), key=lambda p: (-(p["spend"] or 0), p["program_name"]))
        st.dataframe(
            [{"Program": p["program_name"], "Budget": f"${int(p['spend']):,}", "Verdict": p["verdict"]} for p in programs],
            use_container_width=True,
            hide_index=True,
        )
        _note(COPY["association"] + " The evidence behind each verdict is on the Marketing page.")
    with st.expander("The summary in words"):
        skip = {"goal", "counts_note", "notes", "quality", "credit", "stage_counts", "attention"}
        for item in summary(conn, review):
            key = item.get("item_key") or ""
            if key in skip or key.startswith("budget-"):
                continue
            _say(ui.plain(item["text"]))


# ----------------------------------------------------------------------------- For the partners


def _partners(conn, dates: list[str], review: str, user: dict, info: dict | None = None) -> None:
    """One screen for a partner meeting: is it working? Counts only, in plain words (dashboard/partners.py).
    Every number is one another page shows; nothing is decided or worked out here, and no model is called."""
    keys = [item["key"] for item in partners.PERIODS]
    labels = {item["key"]: item["label"] for item in partners.PERIODS}
    chosen = st.session_state.get("partners_period")
    page = partners.build(conn, dates, review, user, info, chosen if chosen in keys else partners.DEFAULT_PERIOD)
    period = page["period"]
    if not page["companies"]:
        st.info("No companies on this review date." if page["whole"] else "No company on the list names you as its owner on this date.")
        return
    st.subheader(partners.PAGE)
    _html(
        f'<div class="ch-hero"><div><p class="label">AS OF {ui.esc(ui.long_date(review).upper())} · {ui.esc(page["whose"].upper())}</p>'
        f'<p class="action">{ui.esc(page["headline"])}</p><p class="who"><b>{ui.esc(page["more"])}</b></p></div>'
        f'<p class="why">{ui.esc(page["aside"])}</p></div>'
    )
    if page["moved_date"]:
        _note(page["moved_date"])  # today follows the data: the same sentence as in the sidebar

    # the period moves with the review date: no date is written in a heading
    st.radio("Period", keys, index=keys.index(period["key"]), format_func=labels.get, horizontal=True, key="partners_period")
    _note(period["note"])

    st.markdown("#### Where the companies stand")
    table = [{"Stage": row["label"], "Companies": row["n"], "Change": partners.change_words(row["change"])} for row in page["stages"]]
    # short headings and narrow number columns, so the stage's words fit on a phone too
    st.dataframe(
        table,
        use_container_width=True,
        hide_index=True,
        height=35 * (len(table) + 1) + 4,
        column_config={
            "Companies": st.column_config.NumberColumn("Companies", width="small"),
            "Change": st.column_config.TextColumn("Change", width="small", help=f"Companies at this stage now, less the companies at it at the start of the period. {period['note']}"),
        },
    )
    # each count opens: press a stage and its companies open in a box over the page
    counted = {row["stage"]: row for row in page["stages"] if row["n"]}
    picked = _partners_choice("Press a stage to see its companies", [(stage, f"{stage_label(stage)} · {row['n']}") for stage, row in counted.items()], "partners_stage")
    if picked in counted:
        items = page["at_stage"][picked]
        _partners_box(
            f"{counted[picked]['label']}: {len(items)} {'company' if len(items) == 1 else 'companies'}",
            "",
            [{**item, "text": f"is at {item['label']}. Next step: {item['step']}"} for item in items],
            "stage",
        )

    st.markdown(f"#### Signed {period['words']}")
    if not page["signed_in"]:
        _note(f"No company signed {period['words']}.")
    _partners_lines(page["signed_in"], "signed")

    st.markdown(f"#### What else changed {period['words']}")
    for title, items, empty, group in (
        ("Moved forward", page["forward"], "No other company moved forward.", "forward"),
        ("Went quiet, moved back or closed", page["other"], "No company went quiet, moved back or closed.", "other"),
    ):
        st.markdown(f"**{title}**")
        if not items:
            _note(empty)
        _partners_lines(items, group)
    if page["programs"]:
        st.markdown(f"#### {page['programs_title']}")
        st.dataframe(
            [
                {
                    "Program": program["name"],
                    "Budget": partners.money(program["budget"]),
                    "Companies it touched": program["touched"],
                    "Of those, moved forward": program["moved"],
                    "Verdict": program["verdict"],
                }
                for program in page["programs"]
            ],
            use_container_width=True,
            hide_index=True,
            height=35 * (len(page["programs"]) + 1) + 4,
        )
        _note(page["association"] + (" The evidence behind each verdict is on the Marketing page." if "Marketing" in access.pages(user) else ""))
        # each program opens: the companies it touched, as the Marketing page lists them
        by_id = {program["program_id"]: program for program in page["programs"]}
        program_id = _partners_choice("Press a program to see the companies it touched", [(key, program["name"]) for key, program in by_id.items()], "partners_program")
        if program_id in by_id:
            _partners_touched(conn, review, user, by_id[program_id], page["whole"])  # in a box over the page

    st.markdown("#### What we still do not know")
    lines = "".join(f"<li>{ui.esc(line)}</li>" for line in page["unknown"]) or "<li>Nothing is waiting on this date.</li>"
    _html(f'<div class="ch-card ch-ask"><ul>{lines}</ul></div>')

    st.download_button(
        "Download this page",
        data=partners.markdown(page),
        file_name=partners.file_name(page),
        mime="text/markdown",
        help="One sheet with the same words and numbers, to take to the meeting. It opens in any text editor.",
    )
    _note("These are counts of what has happened, read from the records on file. Nothing on this page is worked out here; each number is the one its own page shows.")


def _partners_touched(conn, review: str, user: dict, program: dict, whole: bool) -> None:
    """A box over the page: the companies one program touched since the launch. An account leader gets the
    names of their own companies and the count of the others."""
    found = partners.touched(conn, review, user, program["program_id"])
    total = found["total"]
    said = f"{program['name']} touched {total} {'company' if total == 1 else 'companies'} since the launch. A touch is a recorded signal for this program; it is not a sale."
    if program["touched"] is not None and program["touched"] != total:
        said += f" The table counts {program['touched']}: the companies it touched before they moved forward."
    if not whole:
        mine = len(found["mine"])
        said += f" {mine} of them {'is' if mine == 1 else 'are'} yours."
    _partners_box(
        program["name"],
        said,
        [
            {**item, "text": f"is at {item['label']}. First touch {ui.long_date(item['first'])}, last touch {ui.long_date(item['last'])}."}
            for item in found["mine"]
        ],
        f"touched-{program['program_id']}",
    )


def _partners_choice(title: str, options: list[tuple[str, str]], state_key: str, per_row: int = 4) -> str | None:
    """A row of buttons, one for each count. Returns the key of the one that was pressed just now, or None:
    its companies open in a box over the page, and the page under it does not change."""
    st.caption(title)
    pressed = None
    for start in range(0, len(options), per_row):
        for column, (key, label) in zip(st.columns(per_row), options[start : start + per_row], strict=False):
            if column.button(label, key=f"{state_key}-{key}", use_container_width=True):
                pressed = key
    return pressed


def _partners_box(title: str, said: str, items: list[dict], group: str) -> None:
    """The companies behind one count, in a box over the page. Each line has an Open button that goes to the
    company's page. Closing the box (its X, Escape, or a press outside it) leaves the page as it was."""

    def body() -> None:
        if said:
            _note(said)
        if not items:
            _note("None of your companies.")
        for item in items:
            card, button = st.columns([6, 1], vertical_alignment="center")
            with card:
                _html(f'<div class="ch-rowc"><div class="ch-card" style="padding:10px 14px"><b>{ui.esc(item["name"])}</b> {ui.esc(item["text"])}</div></div>')
            if button.button("Open", key=f"partners-box-{group}-{item['account_id']}", on_click=_open_company, args=(item["name"],), help=f"Open {item['name']}", use_container_width=True):
                st.rerun()  # the whole page, so the company's page opens and the box closes

    st.dialog(title, width="large")(body)()


def _partners_lines(items: list[dict], group: str) -> None:
    """Lines of one group: the first few on the page, the rest folded away. Each has its Open button."""
    for item in items[: partners.LINES_SHOWN]:
        _partners_line(item, group)
    rest = items[partners.LINES_SHOWN :]
    if rest:
        with st.expander(f"{len(rest)} more"):
            for item in rest:
                _partners_line(item, group)


def _partners_line(item: dict, group: str = "") -> None:
    """One company: the sentence, and a button that opens the company's page."""
    card, button = st.columns(ROW, vertical_alignment="center")
    with card:
        _html(f'<div class="ch-rowc"><div class="ch-card" style="padding:10px 14px"><b>{ui.esc(item["name"])}</b> {ui.esc(item["text"])}</div></div>')
    button.button("Open", key=f"partners-open-{group}-{item['account_id']}", on_click=_open_company, args=(item["name"],), help=f"Open {item['name']}", use_container_width=True)


# ----------------------------------------------------------------------------- Marketing


_MONEY = {"campaign_cost", "pipeline_value", "average_deal_size", "primary_deal_size", "cost_per_lead", "acquisition_cost"}
_COUNTS = {"leads", "mqls", "sqls", "opportunities", "probable_left_out", "deals"}


def _big(row: dict) -> str:
    """The one number a tile leads with, when the measure has one that reads alone."""
    value = row.get("value_num")
    if value is None:
        return ""
    if row["measure_key"] in _MONEY:
        return f"${int(value):,}"
    if row["measure_key"] in _COUNTS:
        return f"{int(value):,}"
    if row["measure_key"] == "cycle_days":
        return f"{int(value)} days"
    return ""


def _tiles(rows: list[dict], strip_window: bool = False) -> str:
    tiles = []
    for row in rows:
        label = re.sub(r",\s*\d+ days$", "", row["label"]) if strip_window else row["label"]
        big = _big(row)
        number = f'<p class="big">{ui.esc(big)}</p>' if big else ""
        detail = f'<p class="detail" title="{ui.esc(row["detail"])}">{ui.esc(row["detail"])}</p>' if row.get("detail") else ""
        tiles.append(
            f'<div class="ch-tile"><p class="label"><span>{ui.esc(label)}</span><span class="ch-tag">{ui.esc(row["kind"])}</span></p>'
            f'{number}<p class="value">{ui.esc(row["value_text"])}</p>{detail}</div>'
        )
    return f'<div class="ch-tiles">{"".join(tiles)}</div>'


def _marketing(conn, review: str) -> None:
    measures = marketing_measures(conn, review)
    programs = marketing(conn, review)
    st.subheader(f"Marketing on {ui.long_date(review)}")
    _note(COPY["association"])
    if not measures:
        st.info("No marketing measures for this date.")
    else:
        firm = [row for row in measures if row["scope"] == "firm" and row["window_days"] is None]
        _html(_tiles(firm))
        _note(COPY["measures_unweighted"] + " " + COPY["measures_illustration"])
        st.markdown("**Companies that first reached a stage in the last 30 and 330 days**")
        left, right = st.columns(2)
        for column, window in ((left, 30), (right, 330)):
            with column:
                window_rows = [row for row in measures if row["scope"] == "firm" and row["window_days"] == window]
                st.markdown(f"*{window} days*")
                if window_rows:
                    _html(_tiles(window_rows, strip_window=True))
                else:
                    st.info(f"No {window}-day counts for this date.")
        _note(COPY["measures_windows"])
    if not programs:
        st.info("No marketing comparison for this date.")
        return
    st.markdown("**Programs: budget, verdict and companies touched in the last 30 and 330 days**")
    st.dataframe(
        _program_window_table(measures, programs),
        use_container_width=True,
        hide_index=True,
        column_config={
            "30 days": st.column_config.NumberColumn("30 days", help="Companies the program touched in the 30 days before the review date."),
            "330 days": st.column_config.NumberColumn("330 days", help="Companies the program touched in the 330 days before the review date."),
        },
    )
    with st.expander("What each program is associated with"):
        for program in programs:
            text = program["text"].replace(COPY["association"], "").replace("  ", " ").strip()
            _say(f"**{program['program_name']}** · ${int(program['spend']):,} · {program['evidence_level']} · **{program['verdict']}**")
            _say(text)
    _note(ui.plain(credit_notice(conn, review)))
    st.markdown("**Which companies a program touched**")
    by_name = {program["program_name"]: program for program in sorted(programs, key=lambda p: p["program_name"])}
    left, right = st.columns([2, 1])
    name = left.selectbox("Program", list(by_name), key="touch_program")
    windows = {"Last 30 days": 30, "Last 330 days": 330, "Since the launch": None}
    window = windows[right.selectbox("When", list(windows), index=1, key="touch_window")]
    touched = program_touches(conn, by_name[name]["program_id"], review, window)
    if not touched:
        st.info(f"{name} touched no company in this period.")
    else:
        st.dataframe(
            [
                {
                    "Company": row["account_name"],
                    "Stage on this date": stage_label(row["stage"]) if row["stage"] else "",
                    "First touch": ui.short_date(row["first_touch"]),
                    "Last touch": ui.short_date(row["last_touch"]),
                    "Touches": row["touches"],
                }
                for row in touched
            ],
            use_container_width=True,
            hide_index=True,
            height=min(35 * (len(touched) + 1) + 4, 420),
        )
    _note(f"{len(touched)} companies. A touch is a recorded signal for this program that had arrived by the review date. A touch is not a sale.")


def _program_window_table(measures: list[dict], programs: list[dict]) -> list[dict]:
    table = []
    for program in sorted(programs, key=lambda p: (-(p["spend"] or 0), p["program_name"])):
        owned = [row for row in measures if row["scope"] == program["program_id"]]
        by_window = {row["window_days"]: int(row["value_num"] or 0) for row in owned if row["measure_key"] == "companies_touched"}
        cost = next((row for row in owned if row["measure_key"] == "cost_per_lead" and row["window_days"] is None), None)
        table.append(
            {
                "Program": program["program_name"],
                "Budget": f"${int(program['spend']):,}",
                "Verdict": program["verdict"],
                "30 days": by_window.get(30),
                "330 days": by_window.get(330),
                "Cost per lead": f"${int(cost['value_num']):,}" if cost and cost.get("value_num") is not None else (cost["value_text"] if cost else ""),
            }
        )
    return table


# ----------------------------------------------------------------------------- Open data


def _open_data(conn, review: str, user: dict | None = None) -> None:
    st.subheader("Open data")
    add, health = st.tabs(["Add files to the list", "Data health"])
    with add:
        _add_files(conn, review, user or {})
    with health:
        _data_health(conn, review)


# Copy the files to a data set of their own, read them with the AI off and build the one list again (views/today.py).
_add_to_list = today.add


def _add_files(conn, review: str, user: dict) -> None:
    from dashboard import open_data

    st.write(
        "Add CSV exports or an Excel workbook: a target list, deals, activities, proposals or notes. In a workbook, each "
        "worksheet is read as one table. The files are read with the AI off, and every company in them joins the one account "
        "list. A company already on the list keeps its place and gets the new records; a new company is marked “from your "
        "files”. Nothing is guessed, and the demonstration files are never changed."
    )
    uploads = st.file_uploader("Files", type=["csv", "xlsx", "xlsm"], accept_multiple_files=True, key="open_files")
    folder_text = st.text_input("Or a folder on this computer", placeholder="/Users/you/Documents/exports")
    if st.button("Add to the account list", type="primary"):
        if not uploads and not folder_text.strip():
            st.warning("Choose files or type a folder first.")
            return
        try:
            with st.spinner("Reading the files and building the list again…"):
                st.session_state["open_result"] = _add_to_list([(f.name, f.getvalue()) for f in uploads or []], folder_text.strip(), user.get("name") or "")
            st.session_state.pop("removed_result", None)
            st.rerun()
        except (open_data.OpenDataError, book.BookError) as exc:
            st.error(str(exc))
            return
    _removed_card()
    result = st.session_state.get("open_result")
    if result:
        _added_card(result)
        # what these files hold for the companies on the list, and what is different because of them
        if book.current_db() == book.book_db():
            _fresh_card(pipeline_rows(conn, review), review, book.manifest(), "", label=result["label"])
    _sets_list()
    _read_with_ai()
    if not open_data.list_runs():
        st.caption("Two small example folders in this project: practice/inbox and practice/stranger.")


def _added_card(result: dict) -> None:
    cov = result["coverage"]
    st.markdown(f"**What was read from {_md(result['label'])}**", unsafe_allow_html=True)
    a, b, c, d = st.columns(4)
    a.metric("Files read", cov["files_read"], help="Files whose name and headings were recognised. A worksheet of an Excel workbook counts as one file.")
    b.metric("Files not read", cov["files_refused"], help="Unsupported names or missing headings. Listed below. A worksheet of an Excel workbook counts as one file.")
    c.metric("Rows used", cov["rows_used"], help=f"{cov['rows_not_used']} rows were not used: a bad date, a duplicate, or a missing field.")
    added = result.get("added") or {}
    d.metric("New companies", len(added.get("new") or []))
    info = book.manifest() if book.current_db() == book.book_db() else {}
    for line in (book.moved_line(info), book.held_line(info)):
        if line:
            _say(f"**{line}**" if line == book.moved_line(info) else line)
    _note(f"{ASK_AGAIN} A saved answer is never shown for a record that changed.")
    if added:
        if added.get("new"):
            _say(f"New on the list: {', '.join(added['new'])}.")
        if added.get("joined"):
            _say(f"New records for companies already on the list: {', '.join(added['joined'])}.")
        if added.get("skipped_rows"):
            _say(f"{added['skipped_rows']} rows were already on the list and were not added twice.")
        for change in added.get("renamed") or []:
            _say(f"The {change['what']} {change['old']} ({change['company']}) was already in use, so it was kept as {change['new']}.")
    with st.expander("Files, one line each"):
        for line in cov["files"]:
            _say(line)
        if cov["missing"]:
            st.markdown("**Left blank, not guessed**")
            for line in cov["missing"]:
                _say(line)
        # The report of these files alone counts every record after the demonstration's last date as not
        # counted. On the one list the review date follows the records, so that line is said above instead.
        problems = [line for line in cov["problems"] if not (info.get("today") and "the last review date:" in line)]
        # Read alone, a file of client messages names companies it has no list for. On the one list those rows
        # reach their companies, so the line is shown only when the list itself could not link a row.
        if info.get("today") and not book.added_issues().get("UNMATCHED"):
            problems = [line for line in problems if "a row could not be linked to a company" not in line]
        if problems:
            st.markdown("**Logged problems**")
            for line in problems:
                _say(line)


def _sets_list() -> None:
    """Every data set added so far, with Delete. The demonstration list is always there and cannot be deleted."""
    from dashboard import open_data

    runs = [run for run in open_data.list_runs() if run["built"]]
    if not runs:
        return
    st.markdown("**Files added to the list**")
    _note("Everything that was added stays on the list, each in a data set of its own. A wrong file can be taken off again: the list is then built from what is left.")
    by_stamp = {item["stamp"]: item for item in book.manifest().get("sets") or []}

    def take_off(chosen: list[dict], what: str) -> None:
        if _take_off(chosen, what):
            st.rerun()

    for run in runs:
        cols = st.columns([5, 1])
        files = ", ".join(run["files"][:4]) + (f", and {len(run['files']) - 4} more" if len(run["files"]) > 4 else "")
        item = by_stamp.get(run["stamp"]) or {}
        count = f" · {len(item.get('new') or [])} new companies" if item else ""
        when = f"Added {ui.long_date(run['added'])}" if run.get("added") else "Added"
        who = f" by {run['by']}" if run.get("by") else ""
        held = f" · {item['added_rows']} {'row' if item['added_rows'] == 1 else 'rows'} on the list" if item else ""
        reach = item.get("joined") or []
        reached = f" · records for {_name_list(reach, limit=4)}" if reach else ""
        cols[0].markdown(f"**{_md(run['label'])}**{count}  \n{_md(files)}  \n<span class='ch-note'>{_md(when + who + held + reached)}</span>", unsafe_allow_html=True)
        if cols[1].button("Delete", key=f"del-{run['stamp']}"):
            st.session_state["confirm_delete"] = run["stamp"]
        if st.session_state.get("confirm_delete") == run["stamp"]:
            st.warning(f"Delete '{run['label']}'? Its files leave the list and the list is built again without them. The demonstration list is not touched.")
            yes, no = st.columns([1, 1])
            if yes.button("Yes, delete it", key=f"yes-{run['stamp']}", type="primary"):
                take_off([run], f"'{run['label']}' was")
            if no.button("Keep it", key=f"no-{run['stamp']}"):
                st.session_state.pop("confirm_delete", None)
                st.rerun()
    if len(runs) > 1:
        if st.button("Take every added file off the list", key="del-all"):
            st.session_state["confirm_delete"] = "all"
        if st.session_state.get("confirm_delete") == "all":
            st.warning(f"Take all {len(runs)} data sets off the list? The list goes back to the demonstration alone. The demonstration list is not touched.")
            yes, no = st.columns([1, 1])
            if yes.button("Yes, take them all off", key="yes-all", type="primary"):
                take_off(runs, f"All {len(runs)} data sets were")
            if no.button("Keep them", key="no-all"):
                st.session_state.pop("confirm_delete", None)
                st.rerun()


def _removed_card() -> None:
    """After a data set was taken off the list: what went back. Both sides are the rules' own answers."""
    gone = st.session_state.get("removed_result")
    if not gone:
        return
    lines = [f"{gone['what']} taken off the list, and the list was built again from what is left."]
    if gone["last_was"] != gone["last_now"]:
        first = ui.long_date(gone["last_was"]) if gone["last_was"][:4] != gone["last_now"][:4] else ui.long_date(gone["last_was"]).rsplit(",", 1)[0]
        lines.append(f"The review date went back from {first} to {ui.long_date(gone['last_now'])}.")
    else:
        lines.append(f"The review date is still {ui.long_date(gone['last_now'])}.")
    changed = gone["changed"]
    if changed:
        lines.append(f"{len(changed)} {'company is' if len(changed) == 1 else 'companies are'} different now:")
    else:
        lines.append("No company's stage, attention or next step is different.")
    items = "".join(
        f"<li><b>{ui.esc(item['name'])}</b>: "
        + (f"was {ui.esc(item['was'])}, now {ui.esc(item['now'])}." if item["was"] != item["now"] else f"still {ui.esc(item['now'])}; its attention or next step is different.")
        + "</li>"
        for item in changed[:12]
    )
    more = f'<li class="ch-note">And {len(changed) - 12} more.</li>' if len(changed) > 12 else ""
    left = f"<p>{len(gone['gone'])} {'company that came' if len(gone['gone']) == 1 else 'companies that came'} from those files left the list: {ui.esc(_name_list(gone['gone']))}.</p>" if gone["gone"] else ""
    _html(f'<div class="ch-card ch-files"><h3>What went back</h3><p>{ui.esc(" ".join(lines))}</p><ul class="ch-facts">{items}{more}</ul>{left}</div>')


def _read_with_ai() -> None:
    from dashboard import open_data

    if not book.manifest().get("sets") or not book.book_db().exists():
        return
    st.markdown("**Read with AI**")
    state = open_data.ai_state()
    if not state["ready"]:
        st.button("Read with AI", disabled=True)
        st.caption(state["why"])
        return
    est = open_data.ai_estimate(book.book_db())
    calls = sum(row["calls"] for row in est["rows"])
    if not calls:
        st.caption(f"The whole list has been read with {state['model']}. Nothing is left to read.")
        return
    st.write(
        f"The AI ({state['model']}) reads the notes the phrase list missed and explains each company's next step. "
        "Code checks every answer; the rules still decide."
    )
    st.code(est["text"], language=None)
    sure = st.checkbox(f"Yes, spend up to about ${est['total']:.2f} and read the list with AI")
    if st.button("Read with AI", disabled=not sure):
        try:
            with st.spinner("Reading with AI…"):
                book.rebuild(ai="live")
            st.rerun()
        except book.BookError as exc:
            st.error(str(exc))


_ISSUE_WORDS = {
    "SUPPLIED_ID_RENAMED": "an id in your files was already used, so it was kept with a suffix",
    "MISSING_PROFILE": "a profile field was blank and was left blank",
}


def _data_health(conn, review: str) -> None:
    from calder_abm.ai_adviser import quality_line as draft_quality_line
    from calder_abm.ai_reader import quality_line, status_line
    from calder_abm.intake import _ISSUE_LABELS, after_last_review

    unowned = [row[0] for row in conn.execute("SELECT account_name FROM accounts WHERE COALESCE(owner, '') = '' ORDER BY account_name")]
    if unowned:
        shown = ", ".join(unowned[:8]) + (f", and {len(unowned) - 8} more" if len(unowned) > 8 else "")
        st.markdown("**Companies with no owner**")
        _say(
            f"{len(unowned)} companies name no account leader, so only management sees them: {shown}. "
            "To give one an owner, add an Owner column to its target list and add the file again."
        )
    late = after_last_review(conn)
    if late["count"]:
        st.markdown("**Records after the last review date**")
        line = late["line"].lstrip("- ")
        if book.current_db() == book.book_db() and book.manifest().get("today"):
            # on the one list the last review date follows the newest added record, up to the date on this computer
            line = line.replace("The review dates are set in config/scenario.yaml.", "The review date follows the newest record that was added, but never moves past the date on this computer.")
        _say(line)
    st.markdown("**Data quality**")
    st.write("Problems are logged. They are not repaired in silence.")
    _say(quality_line(conn) + " " + draft_quality_line(conn))
    _note(status_line())
    counts, samples = quality(conn)
    words = {**_ISSUE_LABELS, **_ISSUE_WORDS}
    st.dataframe(
        [{"What was found": words.get(row["issue_code"], row["issue_code"].replace("_", " ").lower()), "Times": row["n"]} for row in counts],
        use_container_width=True,
        hide_index=True,
    )
    with st.expander("Examples, with the code the team uses"):
        for sample in samples:
            _say(f"**{sample['issue_code']}.** {sample['detail']}")
    st.markdown(f"**Failure modes on {ui.long_date(review)}**")
    items = failures(conn, review)
    if not items:
        st.info("No failure-mode notes for this date.")
        return
    title = None
    for item in items:
        if item["title"] != title:
            title = item["title"]
            st.markdown(f"*{title}*")
        _say(item["detail"])


if __name__ == "__main__":
    main()
