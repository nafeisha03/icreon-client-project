"""Write the one-file partner view. No server and no outside fonts."""

from __future__ import annotations

from pathlib import Path

from calder_abm.db import connect
from calder_abm.paths import PROJECT, partner_html_path
from calder_abm.payload import dumps

SHELL = PROJECT / "dashboard" / "partner_view" / "shell.html"
STYLE = PROJECT / "dashboard" / "partner_view" / "style.css"
SCRIPT = PROJECT / "dashboard" / "partner_view" / "app.js"


def write_partner_view(db_path: Path, html_path: Path | None = None) -> Path:
    conn = connect(db_path)
    data = script_safe(dumps(conn))
    conn.close()
    html = SHELL.read_text(encoding="utf-8")
    css = STYLE.read_text(encoding="utf-8")
    js = SCRIPT.read_text(encoding="utf-8")
    html = html.replace("/*__STYLE__*/", css)
    html = html.replace("/*__SCRIPT__*/", js)
    # The data goes in last, so no text inside it is ever taken for one of the placeholders above.
    html = html.replace("/*__DATA__*/null", data)
    path = html_path or partner_html_path()
    path.write_text(html, encoding="utf-8")
    print(f"Wrote {path}")
    return path


def script_safe(data: str) -> str:
    """JSON that can sit inside a <script> tag whatever the files held.

    A company name or a note is data, but the browser ends a script at the first "</script>" it meets, even
    inside a string, and what follows would run as code. Every "<" is written as its JSON escape, which the
    browser reads back as the same character. The page shows the text; it never runs it.
    """
    return data.replace("<", "\\u003c")
