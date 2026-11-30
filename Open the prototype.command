#!/usr/bin/env bash
# Double-click on a Mac. The first time it sets itself up (a minute or two, needs the internet once),
# builds the account list, and opens the prototype in your browser. After that it opens in seconds.
cd "$(dirname "$0")"
PY=""
for name in python3.13 python3.12 python3; do
  if command -v "$name" >/dev/null 2>&1 && "$name" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
    PY="$name"
    break
  fi
done
if [ -z "$PY" ] && [ ! -d .venv ]; then
  echo
  echo "This needs Python 3.12 or newer, and it is not on this computer yet."
  echo "Get it from https://www.python.org/downloads/ , install it, then double-click this file again."
  echo
  read -r -p "Press Enter to close this window. " _
  exit 1
fi
if [ ! -d .venv ]; then
  echo "Setting up. This happens once and takes a minute or two."
  "$PY" -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
# A folder set up by an earlier version: the packages that serve the pages, once.
if ! .venv/bin/python -c "import fastapi, uvicorn, python_multipart" 2>/dev/null; then
  echo "Getting the packages that serve the pages. This happens once."
  .venv/bin/pip install -q -r requirements.txt
fi
# With a key file (.env) in this folder, new questions can be sent to the AI. That needs the AI packages, once.
if [ -f .env ] && [ -f requirements-ai.txt ] && ! .venv/bin/python -c "import google.genai" 2>/dev/null; then
  echo "A key file is here. Getting the AI packages, once."
  .venv/bin/pip install -q -r requirements-ai.txt || echo "The AI packages could not be installed. Saved answers still work; new questions do not."
fi
# Build the account list when it is missing or was built by an older version. The saved AI answers are used; no AI is called.
if ! .venv/bin/python -m calder_abm.db data/calder_abm.db >/dev/null 2>&1; then
  echo "Building the account list. A few seconds."
  CALDER_AI=saved .venv/bin/python -m calder_abm.pipeline >/dev/null
fi
# Use the first free port from 8760 up, so another program on that port cannot stop the prototype.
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
# Open the browser once the pages answer.
(
  for _ in $(seq 1 90); do
    if curl -s -o /dev/null "http://127.0.0.1:$PORT"; then
      command -v open >/dev/null 2>&1 && open "http://127.0.0.1:$PORT"
      break
    fi
    sleep 1
  done
) &
echo
echo "The prototype is at http://127.0.0.1:$PORT . Leave this window open while you use it. Close it to stop."
echo
exec .venv/bin/python -m server --port "$PORT"
