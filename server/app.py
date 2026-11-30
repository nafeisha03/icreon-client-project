"""The service: sign-in, the checks on every request, the pages' data, and the built pages.

Every reply to /api/ is JSON. A problem is one sentence a person can read, {"problem": "..."}, and the page shows
it as it is. What a person may see is decided here on every request, from config/roles.yaml (dashboard/access.py):
their role's pages, and for an account leader their own companies only. The browser is never trusted to decide.
"""

from __future__ import annotations

import json
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException

from calder_abm.db import connect, is_current
from dashboard import access, book
from dashboard.views import (
    account,
    add_data,
    ask_ai,
    frame,
    monday,
    partners_page,
    pipeline,
    proof,
    read_ai,
    sign_in,
    today,
)
from server import site
from server.sessions import Sessions

PORT = 8760
COOKIE = "calder_session"
HOSTS = {"127.0.0.1", "localhost"}
READS = {"GET", "HEAD"}
# The pages load their script, styles and typefaces from this service only, and talk to nothing else.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
}
NOT_HERE = "There is nothing at this address."
NOT_THIS_COMPUTER = "This service answers only on this computer (127.0.0.1)."
NOT_FROM_THE_PAGE = "This change did not come from the prototype's own page, so nothing was changed."
NOT_UNDERSTOOD = "The request was not understood. Nothing was changed."
SIGN_IN_FIRST = "Sign in first."
WENT_WRONG = "Something went wrong on this computer. The window where the prototype runs says what."
# One build of the account list at a time: two pages opened together must not both start one.
LIST_LOCK = threading.Lock()


class Problem(Exception):
    """A reply that is a problem: the HTTP status and one sentence for the person."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status
        self.text = text


class SignIn(BaseModel):
    person: str = Field(max_length=64)
    passcode: str = Field(max_length=256)


class Package(BaseModel):
    name: str = Field(max_length=200)


# A file of one's own: at most this much in one go. An export of a few weeks is far smaller.
MOST_BYTES = 25 * 1024 * 1024


def refused(method: str, headers: dict[str, str]) -> tuple[int, str] | None:
    """Why a request is turned away before anything reads it, or None.

    The Host must be this computer, so a web page elsewhere cannot reach the service through a name that points
    here. A change (anything but GET and HEAD) must carry the header X-Calder: 1, which only the page's own script
    sends; a form on another site cannot set it. When the browser names where the change came from, that must be
    this computer too."""
    if urlsplit("//" + headers.get("host", "")).hostname not in HOSTS:
        return 400, NOT_THIS_COMPUTER
    if method not in READS:
        if headers.get("x-calder") != "1":
            return 403, NOT_FROM_THE_PAGE
        origin = headers.get("origin")
        if origin is not None and urlsplit(origin).hostname not in HOSTS:
            return 403, NOT_FROM_THE_PAGE
    return None


class Guard:
    """Checks every request (refused) and adds the safety headers to every reply. No request is logged."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope["headers"]}
        no = refused(scope["method"], headers)
        if no:
            await JSONResponse({"problem": no[1]}, status_code=no[0], headers=HEADERS)(scope, receive, send)
            return
        api = scope["path"].startswith("/api/")

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                for key, value in HEADERS.items():
                    out.setdefault(key, value)
                if api:
                    out["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)


# ----------------------------------------------------------------------------- who is asking


def person(request: Request) -> dict:
    """The person signed in on this browser; a 401 problem when nobody is."""
    user = request.app.state.sessions.who(request.cookies.get(COOKIE))
    if not user:
        raise Problem(401, SIGN_IN_FIRST)
    return user


def page(name: str):
    """A check that the person's role has this page (config/roles.yaml)."""

    def allowed(user: Annotated[dict, Depends(person)]) -> dict:
        if name not in access.pages(user):
            raise Problem(403, f"{name} is not one of your pages.")
        return user

    return allowed


def signed_in(user: dict) -> dict:
    return {
        "signed_in": True,
        "firm": frame.firm(),
        "person": frame.person(user),
        "pages": frame.pages(user),
        "back": frame.back(user),
        "may": frame.may(user),
        "always": frame.ALWAYS,
        "always_short": frame.ALWAYS_SHORT,
    }


def signed_out() -> dict:
    return {"signed_in": False, "firm": frame.firm(), "sign_in": sign_in.screen()}


@contextmanager
def account_list(held: bool = False) -> Iterator:
    """The one account list, built first when added files and the last build disagree, as the dashboard does.
    held: the caller already holds LIST_LOCK (a change to the list is under way)."""
    if held:
        _ensure()
    else:
        with LIST_LOCK:
            _ensure()
    path = book.current_db()
    if not path.exists():
        raise Problem(503, "The account list is not built yet. From the project folder run: python -m calder_abm.pipeline")
    if not is_current(path):
        raise Problem(503, "The account list on this computer was built by an older version of the tool. From the project folder run: python -m calder_abm.pipeline")
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


def _ensure() -> None:
    try:
        book.ensure()
    except book.BookError as exc:
        raise Problem(503, str(exc)) from exc


def _may_ask(conn, user: dict, account_id: str, review: str) -> dict:
    from dashboard import ask

    row = next((item for item in account.rows_for(conn, user, review) if item["account_id"] == account_id), None)
    if row is None:
        raise Problem(404, "That company is not one of yours, or it is not on the list on this date.")
    if not ask.may_ask(user, row):
        raise Problem(403, "Your role does not ask the AI about this company.")
    return row


def list_info() -> dict:
    """What the one list knows about the files added to it (book.manifest), when the list is the one with added files."""
    return book.manifest() if book.current_db() == book.book_db() else {}


def review_on(conn, review: str | None) -> str:
    """The review date asked for, when it is one of the list's; otherwise the last one."""
    from dashboard.queries import reviews

    dates = reviews(conn)
    if not dates:
        raise Problem(503, "The account list has no review dates. From the project folder run: python -m calder_abm.pipeline")
    return review if review in dates else dates[-1]


class Question(BaseModel):
    question: str = Field(max_length=600)
    review: str = Field(max_length=10)
    # True only from the person's own press where the cost is shown: the box ticked, or the button with the cost on it
    live: bool = False


class Note(BaseModel):
    text: str = Field(max_length=4000)
    day: str = Field(max_length=10)
    outcome: str = Field(default="", max_length=200)
    review: str = Field(max_length=10)


# ----------------------------------------------------------------------------- the service


def create_app() -> FastAPI:
    # No page of addresses (it would load its script from the internet), and no tracing: nothing about a request
    # is recorded anywhere.
    app = FastAPI(
        title="Calder Hollis",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False},
    )
    app.state.sessions = Sessions()
    app.add_middleware(Guard)

    @app.exception_handler(Problem)
    async def _problem(_request: Request, exc: Problem) -> JSONResponse:
        return JSONResponse({"problem": exc.text}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _not_understood(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"problem": NOT_UNDERSTOOD}, status_code=422)

    @app.exception_handler(HTTPException)
    async def _http(_request: Request, exc: HTTPException) -> JSONResponse:
        text = {404: NOT_HERE, 405: "This address does not take that kind of request."}.get(exc.status_code, NOT_UNDERSTOOD)
        return JSONResponse({"problem": text}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _went_wrong(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse({"problem": WENT_WRONG}, status_code=500)

    # -- sign-in

    @app.get("/api/session")
    def get_session(request: Request) -> dict:
        user = request.app.state.sessions.who(request.cookies.get(COOKIE))
        return signed_in(user) if user else signed_out()

    @app.post("/api/session")
    def post_session(body: SignIn, request: Request, response: Response) -> dict:
        user = sign_in.check(body.person, body.passcode)
        if not user:
            raise Problem(401, sign_in.NO_MATCH)
        sessions = request.app.state.sessions
        sessions.close(request.cookies.get(COOKIE))  # whoever was signed in on this browser is signed out first
        response.set_cookie(COOKIE, sessions.open(user["id"]), httponly=True, samesite="strict", path="/")
        return signed_in(user)

    @app.delete("/api/session")
    def delete_session(request: Request, response: Response) -> dict:
        request.app.state.sessions.close(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return signed_out()

    # -- the pages' data

    @app.get("/api/monday")
    def get_monday(user: Annotated[dict, Depends(page(frame.TODAY))]) -> dict:
        with account_list() as conn:
            return monday.page(conn, user) | {"today": today.box(user), "read_ai": read_ai.box(user)}

    # -- a company's page: its labels, the next step, the call sheet, and Write back

    @app.get("/api/accounts")
    def get_accounts(user: Annotated[dict, Depends(page("Account"))], review: str | None = None) -> dict:
        with account_list() as conn:
            return account.choose(conn, user, review_on(conn, review))

    @app.get("/api/accounts/{account_id}")
    def get_account(account_id: str, user: Annotated[dict, Depends(page("Account"))], review: str | None = None) -> dict:
        with account_list() as conn:
            found = account.page(conn, user, account_id, review_on(conn, review), list_info())
        if found is None:
            raise Problem(404, "That company is not one of yours, or it is not on the list on this date.")
        return found

    @app.get("/api/accounts/{account_id}/proof")
    def get_proof(account_id: str, user: Annotated[dict, Depends(page("Account"))], review: str | None = None) -> dict:
        with account_list() as conn:
            on = review_on(conn, review)
            row = next((item for item in account.rows_for(conn, user, on) if item["account_id"] == account_id), None)
            if row is None:
                raise Problem(404, "That company is not one of yours, or it is not on the list on this date.")
            return proof.proof(conn, row, on, list_info())

    @app.get("/api/accounts/{account_id}/call-sheet")
    def get_call_sheet(account_id: str, user: Annotated[dict, Depends(page("Account"))], review: str | None = None, download: bool = False) -> Response:
        from dashboard import call_sheet

        with account_list() as conn:
            on = review_on(conn, review)
            row = next((item for item in account.rows_for(conn, user, on) if item["account_id"] == account_id), None)
            if row is None:
                raise Problem(404, "That company is not one of yours, or it is not on the list on this date.")
            sheet = call_sheet.build(conn, row, on, prepared_for=user.get("name") or "")
            name = call_sheet.file_name(row["account_name"], on)
        # the sheet is one page made here from escaped text; its only script is its own Print button
        headers = {
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{name}"',
        }
        return Response(sheet, media_type="text/html; charset=utf-8", headers=headers)

    @app.get("/api/accounts/{account_id}/ask")
    def get_ask(account_id: str, user: Annotated[dict, Depends(page("Account"))], review: str | None = None) -> dict:
        with account_list() as conn:
            on = review_on(conn, review)
            row = _may_ask(conn, user, account_id, on)
            return ask_ai.box(conn, row, on)

    @app.post("/api/accounts/{account_id}/ask")
    def post_ask(account_id: str, body: Question, user: Annotated[dict, Depends(page("Account"))]) -> dict:
        from dashboard import ask

        with account_list() as conn:
            on = review_on(conn, body.review)
            row = _may_ask(conn, user, account_id, on)
            ready = bool(ask.state()["ready"])
            try:
                # a new question is sent only with the person's yes, and only where a key is on this computer
                result = ask.ask(conn, account_id, on, body.question, allow_live=bool(body.live and ready))
            except ask.AskError as exc:
                raise Problem(400, str(exc)) from exc
            cost = ask.estimate(conn, account_id, on)
            return ask_ai.answer(result, row, ready, f"about ${cost['cost']:.3f}")

    @app.post("/api/accounts/{account_id}/notes")
    def post_note(account_id: str, body: Note, user: Annotated[dict, Depends(page("Account"))]) -> dict:
        from dashboard import write_back
        from dashboard.queries import reviews

        with LIST_LOCK:
            with account_list(held=True) as conn:
                dates = reviews(conn)
                row = next((item for item in account.rows_for(conn, user, body.review) if item["account_id"] == account_id), None) if body.review in dates else None
                if row is None:
                    raise Problem(404, "That company is not one of yours, or it is not on the list on this date.")
                if not account.outcome_ok(body.outcome):
                    raise Problem(400, "That outcome is not one of the words the rules know.")
                try:
                    saved = write_back.save(conn, user, row, dates, body.review, body.text, body.day, "" if body.outcome == account.NO_OUTCOME else body.outcome)
                except write_back.WriteBackError as exc:
                    raise Problem(400, str(exc)) from exc
            with account_list(held=True) as conn:
                written = account.written(conn, row, body.review, saved)
            # a note in words the rules do not know: the page offers to read it with AI (the card Today shows)
            return {"written": written, "read_ai": read_ai.box(user) if access.can_add(user) else None}

    @app.delete("/api/accounts/{account_id}/notes/{note_id}")
    def delete_note(account_id: str, note_id: str, review: str, user: Annotated[dict, Depends(page("Account"))]) -> dict:
        from dashboard import write_back

        with LIST_LOCK:
            with account_list(held=True) as conn:
                row = next((item for item in account.rows_for(conn, user, review) if item["account_id"] == account_id), None)
                if row is None:
                    raise Problem(404, "That company is not one of yours, or it is not on the list on this date.")
                try:
                    gone = write_back.delete(conn, user, note_id, review)
                except write_back.WriteBackError as exc:
                    raise Problem(400, str(exc)) from exc
            with account_list(held=True) as conn:
                return {"written": account.written(conn, row, review, gone)}

    # -- Pipeline: every company the person may open, most attention points first

    @app.get("/api/pipeline")
    def get_pipeline(
        user: Annotated[dict, Depends(page("Pipeline"))],
        review: str | None = None,
        q: str = "",
        act_now: bool = False,
        files: bool = False,
        owner: str = pipeline.EVERYONE,
    ) -> dict:
        with account_list() as conn:
            return pipeline.table(conn, review_on(conn, review), user, list_info(), query=q[:200], act_now=act_now, only_files=files, owner=owner)

    # -- For the partners: counts only, each one its own page shows

    @app.get("/api/partners")
    def get_partners(user: Annotated[dict, Depends(page("For the partners"))], review: str | None = None, period: str = "") -> dict:
        from dashboard.queries import reviews

        with account_list() as conn:
            on = review_on(conn, review)
            return partners_page.page(conn, reviews(conn), on, user, list_info(), period)

    @app.get("/api/partners/programs/{program_id}")
    def get_program(program_id: str, user: Annotated[dict, Depends(page("For the partners"))], review: str | None = None) -> dict:
        from dashboard.queries import reviews

        with account_list() as conn:
            on = review_on(conn, review)
            found = partners_page.program(conn, on, user, program_id, list_info(), reviews(conn))
        if found is None:
            raise Problem(404, "That program is not on this page.")
        return found

    @app.get("/api/partners/sheet")
    def get_partner_sheet(user: Annotated[dict, Depends(page("For the partners"))], review: str | None = None, period: str = "") -> Response:
        from dashboard.queries import reviews

        with account_list() as conn:
            on = review_on(conn, review)
            text, name = partners_page.sheet(conn, reviews(conn), on, user, list_info(), period)
        return Response(text, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # -- the week's data: one data package, a file of one's own, or Start again. One change at a time.

    @app.post("/api/monday/package")
    def add_package(body: Package, user: Annotated[dict, Depends(page(frame.TODAY))]) -> dict:
        from dashboard import open_data

        if not access.can_add(user):
            raise Problem(403, "Your role does not add files to the list.")
        with LIST_LOCK:
            found = next((path for name, path in today.packages() if name == body.name), None)
            if found is None:
                raise Problem(409, "That data package is already on the list, or it is not in the folder.")
            try:
                result = today.add([(found.name, found.read_bytes())], "", user.get("name") or "")
            except (OSError, open_data.OpenDataError, book.BookError) as exc:
                raise Problem(400, f"{exc} Nothing from it was stored.") from exc
            return {"said": today.said(result)}

    def chosen_files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
        """The files a person chose, by name: only CSV exports and Excel workbooks, 25 MB together at most."""
        chosen, size = [], 0
        for item in files:
            name = Path(item.filename or "").name
            if not name.lower().endswith(today.SUFFIXES):
                raise Problem(400, f"{name or 'That file'} is not a CSV or Excel export. Nothing was stored.")
            data = item.file.read(MOST_BYTES + 1)
            size += len(data)
            if size > MOST_BYTES:
                raise Problem(413, "These files are larger than 25 MB together. Nothing was stored.")
            chosen.append((name, data))
        if not chosen:
            raise Problem(400, "No files were chosen.")
        return chosen

    @app.post("/api/monday/screen")
    def screen_files(user: Annotated[dict, Depends(page(frame.TODAY))], files: Annotated[list[UploadFile], File()], ai: bool = False) -> dict:
        """What the tool can read in the chosen files, before anything is added: the intake's own dry run. Nothing
        is stored and no list is built. ai: the person pressed the button that carried the cost, so the model is
        asked how to read the tables the rules do not know; it is sent their headings only, never a value."""
        from calder_abm import intake
        from dashboard import headings, open_data

        if not access.can_add(user):
            raise Problem(403, "Your role does not add files to the list.")
        chosen = chosen_files(files)
        with tempfile.TemporaryDirectory(prefix="calder-screen-") as scratch:
            folder = Path(scratch)
            for name, data in chosen:
                (folder / open_data._safe_name(name)).write_bytes(data)
            tables = intake.screen(folder, {})
            found = headings.propose(tables, allow_live=ai)
            found["asked"] = ai
            after = intake.screen(folder, dict(found["proposals"])) if found["proposals"] else None
            shown = found if ai or found["status"] in {"proposed", "failed"} else None
            return {"screen": add_data.screening(tables, shown, after)}

    @app.post("/api/monday/files")
    def add_own_files(user: Annotated[dict, Depends(page(frame.TODAY))], files: Annotated[list[UploadFile], File()], headings: Annotated[str, Form()] = "") -> dict:
        """Add the chosen files to the list. headings: the proposals of the model the person said yes to, as the
        screening sent them (each with its seal); a table without one is read by the rules alone."""
        from dashboard import open_data

        if not access.can_add(user):
            raise Problem(403, "Your role does not add files to the list.")
        chosen = chosen_files(files)
        confirmed = None
        if headings.strip():
            try:
                confirmed = json.loads(headings)
            except ValueError as exc:
                raise Problem(400, NOT_UNDERSTOOD) from exc
            if not isinstance(confirmed, dict) or len(headings) > 200_000:
                raise Problem(400, NOT_UNDERSTOOD)
        with LIST_LOCK:
            try:
                result = today.add(chosen, "", user.get("name") or "", confirmed)
            except (open_data.OpenDataError, book.BookError) as exc:
                raise Problem(400, f"{exc} Nothing from it was stored.") from exc
            return {"said": today.said(result)}

    @app.post("/api/monday/start-again")
    def start_again(user: Annotated[dict, Depends(page(frame.TODAY))]) -> dict:
        from dashboard import open_data

        if not access.can_start_again(user):
            raise Problem(403, "Your role does not start the list again.")
        with LIST_LOCK:
            runs = today.added_runs()
            if not runs:
                return {"went_back": None}
            try:
                gone = today.take_off(runs, today.start_again_what(runs))
            except (open_data.OpenDataError, book.BookError) as exc:
                raise Problem(400, str(exc)) from exc
            return {"went_back": today.went_back(gone)}

    @app.post("/api/monday/read-with-ai")
    def read_with_ai(user: Annotated[dict, Depends(page(frame.TODAY))]) -> dict:
        """The one live call the page makes besides Ask: the notes reader, after the person pressed the button that
        carried the cost. The next-step drafts replay their saved answers (CALDER_AI_STEPS=reader). Never a key."""
        import os

        from calder_abm.ai_mode import STEPS

        if not access.can_add(user):
            raise Problem(403, "Your role does not add files to the list.")
        with LIST_LOCK:
            offered = read_ai.box(user)
            if not offered or not offered["button"]:
                raise Problem(409, (offered or {}).get("why") or (offered or {}).get("line") or "There is nothing to read with AI. Nothing was sent.")
            previous = os.environ.get(STEPS)
            os.environ[STEPS] = "reader"
            try:
                book.rebuild(ai="live")
            except book.BookError as exc:
                raise Problem(400, str(exc)) from exc
            finally:
                if previous is None:
                    os.environ.pop(STEPS, None)
                else:
                    os.environ[STEPS] = previous
            with account_list(held=True) as conn:
                return {"said": read_ai.said(conn)}

    # the kinds of request the pages send; any other kind is answered "does not take that kind of request"
    @app.api_route("/api/{rest:path}", methods=["GET", "HEAD", "POST", "DELETE"], include_in_schema=False)
    def no_such_address(rest: str) -> None:
        raise Problem(404, NOT_HERE)

    # -- the built pages: their files, and for every other address the one page that draws them all

    if site.ASSETS.is_dir():
        app.mount("/assets", StaticFiles(directory=site.ASSETS), name="assets")
    else:

        @app.get("/assets/{rest:path}", include_in_schema=False)
        def no_assets(rest: str) -> None:
            raise Problem(404, NOT_HERE)

    @app.get("/{path:path}", include_in_schema=False)
    def pages(path: str) -> Response:
        if not site.INDEX.exists():
            return PlainTextResponse(site.NOT_BUILT, status_code=503)
        return FileResponse(site.INDEX, media_type="text/html", headers={"Cache-Control": "no-cache"})

    return app
