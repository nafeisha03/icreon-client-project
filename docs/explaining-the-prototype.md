# The Calder Hollis prototype, explained

A plain-words guide for a teammate, or for anyone who has not seen the tool before. It says what the tool does, how it decides, what it does not do, the story of the demo, and the questions you are likely to get.

## What it is

Calder Hollis is a fictional accounting firm. It has a new service, "AI Assurance and Controls", and a list of companies it wants to win as clients.

The prototype reads the firm's exports (meetings, proposals, notes, deals, client messages) and tells an account leader four things about each company:

1. **Who to call.**
2. **What to do next.**
3. **Why.**
4. **What we still do not know.**

Every answer points to the records it rests on. All the data is synthetic: the companies, the people and the records were made up for the demonstration.

## Who uses it

The presentation shows one user: **Daniel Reyes, an account leader.** He is the only person the sign-in screen offers.

He sees his own 30 companies: a first page for the week, the list, a page for each company, and one page for a partner meeting. Three other account leaders have 30 companies each and would see the same pages for theirs.

Three more roles are built and kept behind a setting, so they can be shown again later: a marketing leader, management, and a data admin.

There are 123 companies in the demonstration. 120 are on the firm's target list, 30 for each account leader.

## How a decision is made

No model decides anything. Written rules do, in four steps.

1. **Read the files.** Each row becomes a record with two dates: when it happened and when it arrived. What cannot be read is refused or left blank, and the tool says so. Nothing is guessed.
2. **Turn records into signals.** A meeting with a decision maker, a proposal sent, a verbal yes, an open conflict check. A note is read with a list of known phrases. A sentence that doubts or denies a step is not counted.
3. **Apply the rules.** For each company the rules give a stage, a trend, a confidence, an attention label and one next step.
4. **Show the records.** Every decision lists the records behind it, down to the file and the row.

The words on the pages:

- **Stage:** Identified, Qualified, Discovery, Proposal, Verbal win, Signed, Stalled, Closed lost.
- **Attention:** Act now, Push, Find out, Nurture, Reduce spend, Won.
- **Known, Inferred, Unknown:** every statement is one of the three. An inference is never shown as a fact.

A record counts only once it has happened and has arrived. So the tool never uses something from the future.

## The tool's "today"

The tool's today is the newest record it has.

- The demonstration ends on November 11, 2026.
- Add a file with newer records and the review date moves to the newest day in it. The page says so: "Review date moved from November 11 to November 16, 2026 because of the records added."
- Each day that has added records stays on the list. So you can compare today with yesterday.
- The date never moves past the date on the computer. A record dated in the future is stored and counted when its day comes.
- When the date moves, time passes for every company. A company with no new record can go quiet. The page names it.

## What Daniel does each week

This is the story of the live demo (`docs/demo-daniel.md`). Five small files, the data packages, stand for five weeks. Each is a Monday's export with the records of the week before it. They are in the folder `Data packages`, and the Today page offers them by name.

| Week | What arrives | What the rules say |
|---|---|---|
| Week 1, November 16 | Three client messages, a meeting, a note | Nimblepath Software moves to Discovery. Hart & Voss Logistics goes quiet and is Stalled: no record arrived and its conflict check is still open. |
| Week 2, November 23 | A proposal, a meeting, two client messages | South Line Bank moves to Proposal and becomes the first thing to do. |
| Week 3, November 30 | Three meetings (one is the walkthrough, one the verbal yes), a note, two client messages | ABC Corp moves to Verbal win. Drumlin Foods comes back from Stalled. |
| Week 4, December 7 | Two meetings, a note, a client message | Hart & Voss Logistics is back at Discovery. Blue Gate Retail asks for a meeting. |
| Week 5, December 14 | A signed deal, a note, a client message | ABC Corp is Signed. Golden Glen Clinics goes quiet: nothing new arrived for it. |

Each week Daniel does the same four things:

1. **He adds the week's data package** at the top of the Today page: one press, no file to look for. The list is built again in a few seconds. He can also add any file of his own there, in **Add new data**: the page first says what it can read in the file, and only then does he add it.
2. **He reads what changed.** A card lists the records that arrived. He can open any line and see the row from the file.
3. **He opens the company the page points at.**
4. **He does one thing.** He writes back what happened on a call, he asks the AI a question about the company, or he prepares a one-page call sheet. A note written in words the rules do not know counts for nothing until he presses **Read the new notes with AI**, with the cost on the button; the AI reads it with an exact quote, and code checks the answer.

His page uses one word, in its own colour, for each group of companies: **Act** (a proposal or a verbal yes is in motion), **Push** (the company is moving; take the next step), **Verify** (a question is open; answer it first), **Revive** (it went quiet; one call, then stop), **Changed** (the stage is different from last time) and **Hold** (nothing is needed this week).

Under the greeting, a row of marks shows the same thing as a picture: one mark for each of his 30 companies, in the colour of what it needs this week. The grey ones need nothing.

The sign-in screen shows the four questions the tool answers for each company: who do I call, what do I do next, why, and what do we still not know.

Every page follows one rule: the top says only what Daniel has to do, and the proof is folded away at the bottom, one press away. A company's page shows the next step, three actions (Prepare the call, Ask AI, Write back what happened) and the questions to confirm; everything else is under "Background and proof".

The demo plays three weeks in three minutes. Week 4 and Week 5 are kept for "give it another week".

## Where the AI is, and where it is not

- **The rules decide. The AI explains.** The AI never chooses a stage or a next step.
- **Ask AI.** Daniel types a question, or presses the one offered. The AI gets only that company's record, with the names replaced. Code checks every sentence: a date or an amount must be on a record that the same sentence points to. An answer that fails is not shown. The number beside a sentence opens the record behind it. Every answer carries the tag "Draft", and after it come the questions to ask next.
- **A file in another format.** Before a file is added, the page says what the tool can read in it. For a table the rules do not know, Daniel can press "Ask AI how to read it", with the cost on the button. The AI sees the headings only, never the data. It proposes which heading is which column, code checks the proposal, and Daniel says yes or no. After that the same rules read every row. The AI never reads a row and never changes a value.
- **When the records change, the AI answers again.** A saved answer fits one record exactly. After a new file or a new note the record is different, so the saved answer is not used. The page says the records changed and offers one button, "Answer again from the new records", with the cost on it. The tool never sends a question by itself.
- **The cost is shown first.** One question costs about $0.004 at most. A new question needs the key and the internet. An answer is saved the first time, so the same question on the same record needs neither after that, and under "Sources" the page says "A saved answer". The tool comes with saved answers for the four offered questions on the demo's three companies (Hart & Voss Logistics after Week 1, South Line Bank after Week 2, ABC Corp after Week 3).
- **Everything else needs no AI and no internet:** adding files, the first page, the records behind a decision, the call sheet, writing back.

## What it does not do

- **No forecast and no win probability.** The firm wants to know who to call and why, not a number nobody can check. Attention points add up written rules. They are not a probability.
- **No live connection.** The data comes from CSV and Excel files. The weekly data packages are exports made for the demo.
- **No real security.** The sign-in is for the demonstration. The passcodes are in a settings file.
- **Tone is a reading, not evidence.** The tool reads the tone of messages from a word list. No rule uses it.
- **It does not say a marketing program caused a sale.** The marketing numbers are associations.

## Questions you may get

| Question | Answer |
|---|---|
| Is the $1.2 million working? | Daniel opens "For the partners": 4 of his 30 companies are signed, across the practice 21 are signed against a goal of 12, and each marketing program shows what it cost, how many companies it touched, how many of those moved forward, and its verdict. Counts of what happened, not a forecast. |
| What changed in the last six months, or the last twelve? | The same page has a period choice: last 6 months, last 12 months, or since launch. It shows where the companies stand now, what was signed in the period, and what else changed. |
| How much was spent on one company? | The files hold a budget for each marketing program, not a cost for each company. So the tool gives an estimate by one written rule: a program's budget is shared equally among the companies it reached. Open the company, then "Background and proof", then "Marketing spend": the figure and the programs behind it. "For the partners" lists the figure for each of Daniel's companies, and the sheet to download carries the same table. It shows where the money went, not what caused a sale. |
| Which companies are behind a number? | Press the number. On "For the partners" each stage and each marketing program opens its companies in a box, each with its next step. |
| If the records change, does the AI repeat its old answer? | No. A saved answer is used only for exactly the same record; after a new file or note the page says the records changed, and one press answers again from the new records. |
| What if the data is in another format? | The file is screened before anything is added. An export with other names for its columns is usually read, because the rules know many names. A sheet the rules do not know is not read, and the page says so. Then the AI can propose which heading is which; it sees the headings only, and a person says yes or no. A row the rules cannot use, such as a date written another way, is refused and named. |
| What if I give you data from today? | The tool's today is the newest record it has. Add this week's file and the list is built again as of its newest record. |
| How do I know the AI is not making this up? | Every fact in an answer points to a numbered record you can open, down to the row of the file. An answer that fails that check is not shown. |
| Does the AI decide anything? | No. Written rules choose the stage and the next step. The AI only explains, and its text is labelled a draft. |
| Is the data real? | No. It is all synthetic, built to a planted story. An answer key checks that the tool reads the story right: 76 of 76 checks match. |
| What would break on real data? | An inspection on November 14, 2026 found 14 problems and 12 are fixed. The two that are left need a decision about a rule: company names that look alike are merged, and a real email open can be dropped as a mail program's copy. |
| Why no forecast? | It was agreed with the project partner. A count of what happened can be checked. A forecast cannot. |
| Can a wrong file be undone? | Yes. A file that cannot be read is refused on the way in. Files that were added come off the list again with "Start again", and the page says what went back. |
| Does the data stay when you add more? | Yes. Each file is kept as its own data set. Week 2 is built on top of Week 1, and Week 1's answers do not change. |
| How long does it take to build the list again? | A few seconds for 123 companies. In the inspection, 3,000 companies with 60,000 activities took 1 minute 45 seconds. |
| Who sees what? | The presentation shows one user, the account leader, who sees only their own 30 companies, plus the totals of the practice on the partner page. Roles for marketing, management and a data admin are built too and can be switched on again. |
| Is the sign-in real security? | No. It is a demo sign-in, and the tool says so on the sign-in screen. |
| Why did a company go quiet with no new record? | Time passed. When the review date moves, a company that has been silent long enough is called Stalled. The page names it. |

## How to run it

- Start it with `bash start.sh` in the project folder, or with the dashboard launcher. The pages open in the browser, usually at http://127.0.0.1:8760. (`bash start.sh --old` opens the earlier dashboard, with the same rules.)
- Sign in as Daniel Reyes with `daniel-2026`.
- The data packages are in the folder `Data packages`. The Today page offers them in order, at the top of the page: press **Add the data package**.
- To start again, open **Start again** at the foot of the Today page and press **Take every added file off the list**.
