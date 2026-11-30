# Calder Hollis Account Intelligence

A working prototype that tells an account leader at a consulting firm which companies need him this week, what to do next, who to contact and why. Every answer opens to the record it rests on.

Fall 2026 class project with Icreon (contact: James Partsch). Team Data Dreamers: Prithvi Gali and Nafeisha.

All data is synthetic. Calder Hollis, its companies, people and records are made up by a program in this repository.

---

## What we did

**The problem.** Calder Hollis (a made-up accounting firm) launched an AI Assurance and Controls practice on November 12, 2024. The goal: 12 signed engagements by May 12, 2026, about $340,000 each, from a $1.2 million marketing budget. A sale takes about 11 months. What the firm knows about each target company is spread over 16 kinds of export file (CRM, proposals, notes, email, events, ads, billing and more). No one place answers:

1. Which company should we focus on?
2. Whom do we contact, what do we do next, and why?
3. Is the company moving forward?
4. What do we still not know?

The partners also ask: "We put $1.2 million into this. Is it working?"

**What we built.** A pipeline of written rules that reads the exports and, for each company, decides:

- the stage (Identified, Qualified, Discovery, Proposal, Verbal win, Signed, Stalled, Closed lost),
- the trend and how confident the evidence is,
- who to look at first,
- one next step, with one person and one reason.

The dashboard shows the result, and every line traces back to its file and row. A small AI model is used in four places, only to read or explain and never to decide. Code checks every AI answer before it is shown.

**The result.** On the synthetic data the rules match the planted answer key on 76 of 76 checks. The demo plays three weeks of one account leader's work live in about three minutes. It was shown at the Icreon speed run on November 24, 2026.

**How the project went:**

| When (2026) | Step |
| --- | --- |
| October | A first prototype; set aside on October 21 because it did not cover the brief. We started again. |
| October to November 7 | The rules pipeline, the synthetic data with a planted story, and the answer key (76 of 76). |
| November 2 to 8 | The AI notes reader. Three models were compared by a rule fixed before any result; Gemini 3.1 Flash-Lite was chosen. |
| November 9 to 15 | The dashboard: one account list, sign-in with one view per role, tone of messages, Excel files, Write back after a call, Ask AI, the call sheet, the weekly data packages. |
| November 14 | A full inspection: 12 problems found and fixed. |
| November 18 to 21 | The dashboard moved from Streamlit to React pages on a small Python service. The demo was broken on purpose to find what could stop it. |
| November 24 | The speed run at Icreon. |
| November 26 to 28 | A review of the whole prototype, then the handover sheet, cover for leave, a forecast, CRM exports linked by ID, a voice note, search, and a test from six sides (1,240 tests passed). |

The full record, with what worked and what did not, is in the project book and in `docs/HANDOFF.md`.

---

## How to start the dashboard

### What you need

- **Python 3.12 or 3.13.** On a Mac, not Apple's built-in Python 3.9: install Python from python.org or Homebrew. Python 3.14 is too new for one of the packages.
- **Git**, and access to this repository.
- The internet **once**, the first time, to download the packages. After that it runs offline.
- **Node 20 or newer** only if you change the web pages.

### Start it

```bash
git clone https://github.com/nafeisha03/icreon-client-project.git
cd icreon-client-project
bash start.sh
```

`start.sh` does everything:

1. It makes a Python environment in `.venv` and installs the packages in `requirements.txt`.
2. It generates the synthetic data and builds the database.
3. It opens the dashboard at <http://127.0.0.1:8760>. If that port is busy it uses the next free one, and the window says which.

On a Mac you can double-click **Open Calder Hollis.command** instead. Leave the window open while you use it; close it to stop.

### Use it

1. **Sign in** as **Daniel Reyes** with the passcode `daniel-2026`. This is a demonstration passcode, not a real password.
2. On **Today**, press **Add the data package** to add Week 1. The page says which of Daniel's 30 companies need him this week.
3. Open a company to see its next step, then try **Prepare the call**, **Ask AI** and **Write back what happened**.
4. Add Week 2 and Week 3 the same way and watch the companies move.
5. Open **For the partners** for the counts a partner meeting needs.
6. To begin again, use **Start again** at the foot of Today.

The whole demo, step by step, is in `docs/demo-daniel.md`.

### Turn on the AI (optional)

Everything works without a key: the demo uses AI answers that were saved after they passed the checks. To ask new questions:

1. Install the AI package:

   ```bash
   .venv/bin/pip install -r requirements-ai.txt
   ```

2. Get an API key for Google Gemini from Google AI Studio.
3. In the project folder, copy `.env.example` to a new file named `.env`.
4. **Set the key here:** on the line `GEMINI_API_KEY=` in `.env`, paste the key right after the equals sign, and save the file.
5. Run `bash start.sh` again. That's it, you are all set.

Each AI button shows its cost before anything is sent; a question costs well under one cent. The `.env` file stays on your computer: it is listed in `.gitignore`, so it is never committed or shared.

### Other ways to start

| Command | What it opens |
| --- | --- |
| `CALDER_AI=saved bash start.sh` | The dashboard using only the saved AI answers: no key, no internet |
| `bash start.sh --old` | The earlier Streamlit dashboard, at <http://127.0.0.1:8741> |
| `Calder-Hollis-Partner-View.html` | A one-file partner page that opens in any browser, with no program at all |

---

## Check the results yourself

```bash
.venv/bin/python -m calder_abm.generate_data   # the same synthetic files every time (seed 20261015)
.venv/bin/python -m calder_abm.pipeline        # builds the list; ends with "Evaluation: 76 of 76 checks matched."
.venv/bin/python -m pytest -q                  # all automated tests
.venv/bin/python -m pytest -q -m "not slow"    # a quicker subset
```

---

## What is where

| Folder or file | What it holds |
| --- | --- |
| `calder_abm/` | The pipeline: data generator, file intake, signals, stage, trend, confidence, playbook, notes reader, AI checks, evaluation |
| `config/` | The rules as settings: stages, signals, playbook, priority points, phrases, roles, AI and forecast settings |
| `dashboard/` | Every page's words and numbers, worked out in Python (`dashboard/views/`, one module per page) |
| `server/` | The small web service behind the pages (FastAPI, on 127.0.0.1 only) |
| `web/` | The React pages; `web/dist` is the built copy the service serves |
| `app.py` | The earlier Streamlit dashboard, kept as a backup |
| `data/raw/` | The 16 synthetic export files |
| `Data packages/` | The five weekly Excel files for the demo, and two practice files in other formats |
| `ai_answers/` | AI answers that passed the checks, so the demo needs no key |
| `tests/` | The automated tests |
| `docs/` | The documents below |
| `share/make_zip.py` | Packs a copy to hand over, with a starter and a plain read-me; never a key |

**Documents:**

- `docs/client-brief-1-sales-cycle.md`: Icreon's brief.
- `docs/explaining-the-prototype.md`, `docs/project-document.md`: what it is, in plain words, with pictures.
- `docs/demo-daniel.md`: the demo script.
- `docs/traceability.md`: how a decision is traced to its records.
- `docs/ai-model-decision.md`: how the AI model was chosen.
- `docs/forecast.md`: how the forecast is made and tested.
- `docs/inspection-2026-11-14.md`, `docs/single-points-of-failure.md`: the checks and what they found.
- `docs/HANDOFF.md`: the dated work log.

If you change anything in `web/src`, rebuild the pages with `cd web && npm install && npm run build` and commit `web/dist` with it; a test checks that the two match.

---

## Limits

- **Synthetic data only.** The tool has not yet read a real firm's exports.
- **Files, not a live CRM.** It reads CSV and Excel exports; it connects to no CRM, inbox or calendar.
- **A demonstration sign-in, not security.** The passcodes are plain text in `config/roles.yaml`.
- **The forecast is an estimate.** It ranks companies well but predicts too many signings when tested forward, and it decides nothing.
- **No claim that a marketing program caused a sale.** The marketing figures are associations.
