"""The built React pages (web/dist), and the fingerprint of the sources they were built from.

The built pages are in the repository, so the prototype runs with Python only. When a source in web/ changes, the
pages must be built again (npm run build) and committed with it. The build writes a fingerprint of its sources into
web/dist/source.sha256 (web/vite.config.ts); source_hash() works it out the same way, so a test and the service
can tell when the built pages are older than their sources.
"""

from __future__ import annotations

from hashlib import sha256

from calder_abm.paths import PROJECT

WEB = PROJECT / "web"
DIST = WEB / "dist"
INDEX = DIST / "index.html"
ASSETS = DIST / "assets"
FINGERPRINT = DIST / "source.sha256"
# What the build reads, besides the packages in node_modules. web/vite.config.ts lists the same, in the same way.
SOURCES = ("src", "index.html", "package.json", "package-lock.json", "tsconfig.json", "tsconfig.node.json", "vite.config.ts")
NOT_BUILT = "The pages are not built. In the folder web, run: npm install, then npm run build"
OLDER = "The pages were built from older sources. In the folder web, run: npm run build"


def source_files() -> list[str]:
    """The sources, as paths inside web/ with forward slashes, sorted. Files and folders whose name starts with a
    dot are left out (a computer can add its own, like .DS_Store)."""
    names = []
    for entry in SOURCES:
        path = WEB / entry
        if path.is_dir():
            for item in path.rglob("*"):
                parts = item.relative_to(WEB).parts
                if item.is_file() and not any(part.startswith(".") for part in parts):
                    names.append("/".join(parts))
        elif path.is_file():
            names.append(entry)
    return sorted(names)


def source_hash() -> str:
    """One SHA-256 over every source: its path, then its bytes with Windows line ends read as plain ones."""
    digest = sha256()
    for name in source_files():
        digest.update(name.encode("utf-8") + b"\0" + (WEB / name).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def built_from() -> str:
    """The fingerprint the built pages carry; empty when they carry none."""
    return FINGERPRINT.read_text(encoding="utf-8").strip() if FINGERPRINT.exists() else ""


def problem() -> str:
    """Why the built pages should not be served as they are, in words a person can act on; empty when all is well.
    Without the sources (a copy that carries only the built pages) the pages are taken as they are."""
    if not INDEX.exists():
        return NOT_BUILT
    if (WEB / "src").is_dir() and built_from() != source_hash():
        return OLDER
    return ""
