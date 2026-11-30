#!/usr/bin/env bash
# Create the environment if needed, build the database when it is missing or was built by an older
# version of the rules, and open the pages (React, served by python -m server, on this computer only).
#   bash start.sh          the React pages, at the first free port from 8760 (the browser opens on a Mac)
#   bash start.sh --old    the earlier Streamlit dashboard, at http://127.0.0.1:8741
# The build uses CALDER_AI as set in your shell (off when it is not set); for the saved AI answers run:
# CALDER_AI=saved bash start.sh
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
# Packages added to requirements.txt after the environment was made: openpyxl reads Excel workbooks;
# fastapi, uvicorn and python-multipart serve the React pages.
if ! .venv/bin/python -c "import openpyxl, fastapi, uvicorn, python_multipart" 2>/dev/null; then
  .venv/bin/pip install -q -r requirements.txt || echo "Could not install the packages in requirements.txt. Excel workbooks cannot be read and the React pages cannot open until that works."
fi
if ! .venv/bin/python -m calder_abm.db data/calder_abm.db; then
  .venv/bin/python -m calder_abm.pipeline
fi
if [ "${1:-}" = "--old" ]; then
  exec .venv/bin/streamlit run app.py --server.port 8741 --server.address 127.0.0.1 --server.headless true
fi
# The first free port from 8760, so a second copy, or another program on that port, cannot stop the pages.
PORT=$(.venv/bin/python - <<'PY'
import socket
for port in range(8760, 8780):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            continue
    print(port)
    break
PY
)
[ -z "$PORT" ] && PORT=8760
# Open the browser once the pages answer (on a Mac; elsewhere, open the address the window names).
(
  for _ in $(seq 1 60); do
    if curl -s -o /dev/null "http://127.0.0.1:$PORT/"; then
      if [ "$(uname)" = "Darwin" ]; then open "http://127.0.0.1:$PORT/"; fi
      break
    fi
    sleep 1
  done
) &
exec .venv/bin/python -m server --port "$PORT"
