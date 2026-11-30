"""Start the service: python -m server [--port 8760]. Close the window (or press Ctrl-C) to stop it."""

from __future__ import annotations

import argparse

NEEDS = "This needs the packages in requirements.txt. From the project folder run: .venv/bin/pip install -r requirements.txt"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m server", description="The Calder Hollis prototype, with React pages.")
    parser.add_argument("--port", type=int, default=8760, help="the port on this computer (default 8760)")
    args = parser.parse_args(argv)
    try:
        import uvicorn

        from server import site
        from server.app import create_app
    except ModuleNotFoundError as exc:
        print(f"{NEEDS} ({exc.name} is missing.)")
        return 1
    said = site.problem()
    if said == site.NOT_BUILT:
        print(said)
        return 1
    if said:
        print(said)
    print(f"Calder Hollis: http://127.0.0.1:{args.port}  (on this computer only; close this window to stop)")
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning", access_log=False, proxy_headers=False, server_header=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
