# Three weeks with Daniel: the live demo

About three minutes. One user, three weeks in a row. Each Monday he adds the week's data package, reads what changed, opens the company it points at, and does one thing: he writes back, he asks the AI, he prepares the call.

**Who.** Calder Hollis is the accounting firm. Daniel Reyes works there as an account leader. He looks after 30 companies the firm is trying to win as clients. ABC Corp is one of them. It is a prospect.

**How to read this script.** Each step has three parts.

- **Do** is what you click.
- **Say** is what you say. Keep to it and the demo takes three minutes.
- **The page shows** lists lines to point at. A line in “curly quotes” is on the page word for word at that step. Two tests play the six steps and check every one of them, and every number in the Say lines: `tests/test_demo_script_react.py` through the service behind the pages, and `tests/test_demo_script.py` on the earlier dashboard.

The data is synthetic. The demonstration ends on November 11, 2026. The tool's "today" is the newest record it has: each week's package moves the review date to that Monday. The five weekly files are the data packages. They are in the folder `Data packages` at the top of the project, and the Today page offers them by name, at the top of the page. Each one is a Monday's export with the records of the week before it. They are exports made for the demo, not a live connection.

## Before class, once

1. **Open the pages.** Double-click the dashboard launcher (or run `bash start.sh` in the project folder). It builds the list and opens the pages in the browser; the window names the address, usually http://127.0.0.1:8760. Leave that window open.
2. **Start clean.** Sign in as Daniel Reyes (`daniel-2026`). If the Today page shows **Start again** at the foot of the page, open it, press **Take every added file off the list**, then **Yes, take them all off**. The Today page must offer **Week 1, November 16, 2026** as this week's data package.
3. **Check the AI answer.** Add the packages of Week 1 and Week 2, open South Line Bank, press **Ask AI** and press **What are we doing with South Line Bank?** An answer with the tag "Draft" must appear at once. Open **Sources** under it: it must say "A saved answer". The answer comes with the tool (it was written by the AI on November 15, 2026 and passed the check). Then start again (step 2). Saved answers come with the tool for the four offered questions on three companies: Hart & Voss Logistics after Week 1 (before a note is written on it), South Line Bank after Week 2, and ABC Corp after Week 3. Any other question is new: the page says it has no saved answer and offers one button with the cost on it, **Send this question**. That is a live call: it needs the key in `.env` and the internet. One question costs about $0.004 at most.
4. **Sign out** (the link beside Daniel's name). The demo starts at the sign-in screen, which shows the four questions the tool answers.

## The three weeks

### Step 1. Week 1: Daniel adds the week's data package (40 seconds)

**Do.** Sign in as Daniel Reyes, passcode `daniel-2026`. On the Today page, **This week's data package** shows **Week 1, November 16, 2026**. Press **Add the data package**.

**Say.** "This is Daniel, an account leader. He looks after 30 companies the firm wants to win. Every Monday he adds the week's export from the firm's systems. The tool's today is the newest record it has, so the review date moved from November 11 to November 16. This week 5 records arrived about 4 of his companies, and 9 companies need him: the coloured marks at the top. And 1 company went quiet with no new record: Hart & Voss Logistics is now Stalled. Time passed, and its conflict check is still open."

**The page shows.**

- “2026-11-16 Week 1.xlsx was added: 3 tables read, 5 rows used. Review date moved from November 11 to November 16, 2026 because of the records added.”
- “Your briefing as of November 16, 2026. 30 companies are yours. 9 need you this week.”
- “1 to act”
- “1 to push”
- “4 to verify”
- “3 to revive”
- “Today, November 16, 2026 · 5 records about 4 companies”
- “Nimblepath Software · A discovery meeting was held on November 12, 2026.”
- “ABC Corp · A message from the client arrived, from Elena Voss, CFO. It is dated November 13, 2026.”
- “Hart & Voss Logistics went quiet: it was Discovery and is now Stalled.”

### Step 2. Week 1: he opens the quiet company and writes back (35 seconds)

**Do.** Under "Verify", press **Open** beside Hart & Voss Logistics. Press **Write back what happened**. Type: `Chased the risk partner. Conflict check cleared.` Leave the date and the outcome as they are. Press **Save the note**. It takes a few seconds.

**Say.** "Daniel opens it. The page says why it is stuck: the firm's own conflict check has been open since June 25. He chases the risk partner and writes back what happened. His note is read by the same written rules as every other note. 4 of the 7 answers changed. The next step was to resolve the conflict check. Now it is one revival call to the CFO. The written rules decided that. Not the AI, and not Daniel."

**The page shows.**

- “Your note was saved, and the list was built again.”
- “4 of 7 answers changed. The written rules decided each one.”
- “Next step: was Resolve the open conflict check before the next meeting, now One revival call, then stop spending.”
- “Who: was the risk partner, now Xavier Novak.”
- “was read as a step the rules know: conflict check cleared.”
- “written at the firm by Daniel Reyes”

### Step 3. Week 2: the next week's package (25 seconds)

**Do.** Press **Today** in the menu at the top. The data package now shows **Week 2, November 23, 2026**. Press **Add the data package**.

**Say.** "The next Monday. 4 records arrived about 4 companies. South Line Bank got its proposal, so it moved from Discovery to Proposal. It is now the first thing to do, ahead of ABC Corp. Last week's answers are still on the list: the page compares today with November 16."

**The page shows.**

- “Your briefing as of November 23, 2026. 30 companies are yours. 9 need you this week.”
- “Today, November 23, 2026 · 4 records about 4 companies”
- “South Line Bank · Calder Hollis sent a proposal on November 19, 2026.”
- “Blue Gate Retail · A message from the client arrived, from Gloria Vargas, CFO. It is dated November 18, 2026.”
- “Since November 16, 2026: the companies whose stage is different now.”
- “South Line Bank moved from Discovery to Proposal.”
- “SOUTH LINE BANK · Proposal · Medium confidence”

### Step 4. Week 2: he asks the AI about it (30 seconds)

**Do.** Under "Act", press **Open** beside SOUTH LINE BANK. It is the first dark card. Press **Ask AI**. Press **What are we doing with South Line Bank?** Press a number beside a sentence: the record behind it opens.

**Say.** "Daniel can ask in his own words. The AI gets only this company's record, with the names replaced. It explains. It does not decide: the rules already chose the stage and the next step. Code checks every sentence before he sees it. The number beside a sentence opens the record it rests on. This one is the proposal, from the package he added this week. Under the answer are the questions to ask next. And when new data changes the records, the page says so and the AI answers again."

**The page shows.**

- “Follow up on the proposal.”
- “Answers come only from this company's record as of November 23, 2026. Names are replaced before anything is sent.”
- “Draft”
- “Sources”
- “Ask next”
- “Why is this the next step for South Line Bank?”

The answer's own sentences are the AI's, so they are not written here. They passed the check when they were saved.

### Step 5. Week 3: the third week's package (25 seconds)

**Do.** Press **Today** in the menu at the top. The data package now shows **Week 3, November 30, 2026**. Press **Add the data package**.

**Say.** "The third Monday. 6 records arrived about 3 companies. ABC Corp's General Counsel had his walkthrough, and the CFO gave a verbal yes. So ABC Corp moved from Proposal to Verbal win. Drumlin Foods came back from Stalled after a meeting. Nobody set a stage by hand: the rules read the records."

**The page shows.**

- “Your briefing as of November 30, 2026. 30 companies are yours. 9 need you this week.”
- “Today, November 30, 2026 · 6 records about 3 companies”
- “ABC Corp · A verbal yes was recorded on November 27, 2026.”
- “ABC Corp moved from Proposal to Verbal win.”
- “Drumlin Foods moved from Stalled to Discovery.”
- “ABC CORP · Verbal win · High confidence”
- “Move the verbal yes to a signature.”

### Step 6. Week 3: he prepares the call (25 seconds)

**Do.** Under "Act", press **Open** beside ABC CORP. It is the first dark card. Press **Prepare the call**.

**Say.** "The next step is to move the verbal yes to a signature. Daniel prepares the call: one page with the step, who to call, why, the records behind it, the questions to confirm, the 7 decision makers and the last messages. No AI. It decides nothing. He prints it or downloads it."

**The page shows.**

- “Download the call sheet”
- “Prepared for Daniel Reyes”
- “As of November 30, 2026”
- “November 27, 2026 · Verbal yes”
- “When will this be signed?”
- “It was put together by written rules, not by AI, and it decides nothing.”

**Close.** "Three weeks, one continuous record. Each week's package stayed on the list, the review date followed the data, and at every step Daniel could open the record behind a line. If you want another week, I have Week 4 and Week 5 here."

## Another week

Not part of the three minutes. For "give it another week", and for the speed run on November 24.

### Week 4

**Do.** On the Today page, add the data package **Week 4, December 7, 2026**.

**Say.** "Week 4. Blue Gate Retail answered the seminar invitation two weeks ago. Now it asked for a meeting, so it is on the list of companies to push. And Hart & Voss Logistics is back at Discovery: its CFO met us again."

**The page shows.**

- “Today, December 7, 2026 · 4 records about 4 companies”
- “Blue Gate Retail · A meeting was requested on December 2, 2026.”
- “Hart & Voss Logistics moved from Stalled to Discovery.”

### Week 5

**Do.** On the Today page, add the data package **Week 5, December 14, 2026**.

**Say.** "Week 5. ABC Corp signed. Five weeks, five packages, one company from Proposal to Signed, and every step has its record. And one company went quiet because nothing new arrived for it: Golden Glen Clinics."

**The page shows.**

- “Today, December 14, 2026 · 3 records about 2 companies”
- “ABC Corp · An agreement was signed on December 11, 2026.”
- “ABC Corp signed. It was Verbal win.”
- “Golden Glen Clinics went quiet: it was Proposal and is now Stalled.”

## If something fails

**No internet (step 4).** A question with a saved answer needs no internet: under **Sources** the page says "A saved answer". A saved answer fits one record exactly. If the question is one you typed, the page says "This question has no saved answer for this company on this date." If the record was changed first (a note on South Line Bank, another file), it says "The records of this company changed after this question was answered, so the saved answer is not used." and offers **Answer again from the new records**, which needs the key and the internet. Then say: "The AI is the only part that needs the internet. Everything else you saw is written rules running on this computer." Go to step 5. Steps 1 to 3, 5 and 6 never use the internet.

**The page says "I can't answer that from the record."** That is the check working: the answer held something the record does not, so it is not shown. Say so in one sentence and go on.

**You want to add a file of your own.** In **Add new data**, press **Choose files**. It takes any CSV or Excel export. The page first says what it can read in the file; then press **Add to the list**. (More under "If they ask: what if the data is different?")

**The wrong file was added, a file was added twice, or a company is already further along in step 1.** Files or a note from a rehearsal are still there. At the foot of the Today page, open **Start again**, press **Take every added file off the list**, then **Yes, take them all off**. The page says what went back, and the package of Week 1 is offered again. This is also the answer to "can a wrong file be undone?".

**Saving the note or adding a package takes long.** The whole list is built again by the rules, a few seconds each time. Keep talking: "the same rules are reading it now."

**Nothing happens when you press Save the note.** Press it once more. Your words stay in the box.

**The pages do not open at all.** Double-click the launcher again. If they still do not open, run `bash start.sh --old` in the project folder: the earlier dashboard, with the same rules and the same lines, at http://127.0.0.1:8741 (its data package, Start again and menu are in the sidebar on the left). If that fails too, open `Calder-Hollis-Partner-View.html` in the project folder. It needs no server and no internet. Find ABC Corp and tell its story from it.

## If they ask: can it read a note in other words?

Not part of the three minutes. On any company of Daniel's, press **Write back what happened** and type a note in words the rules do not know, for example `Finance signed off on the spend.` Press **Save the note**. The page says nothing the rules decide changed, and under it a card, **Read the new notes with AI**, says that 1 note was written in words the rules do not know and counts for nothing yet. The same card is on the Today page.

**Say.** "The rules only count words they know, so a note in other words is kept but not counted. The AI can read it, with an exact quote, and code checks every answer. Nothing is sent until I press the button with the cost on it."

On the Mac, where the key is, the card offers **Read it with AI (about $0.001)**; press it, say yes, and the list is built again with the answer (a live call, about a tenth of a cent). On a computer without the key the card says so and offers nothing.

## If they ask: what if the data is different?

Not part of the three minutes. First **Start again** at the foot of the Today page, so the list is the demonstration.

**Do.** On the Today page, in **Add new data**, press **Choose files**. Pick the two files in the folder `Data packages/Other formats`: `HubSpot meetings.csv` and `My call log.csv`. Nothing is added yet: the page says what it can read.

**Say.** "Any file is screened first. The first file is an export from another tool, with other names for the columns. The rules know those names, so it is read. The second is a sheet somebody made by hand. The rules do not know its headings, so it is not read, and the page says so before anything is added. Here the AI can help: it proposes which heading is which. It sees only the headings, never the data, and the cost is on the button. I say yes or no. After that the same rules read every row."

**The page shows.**

- “What the tool can read”
- “activities · 1 row”
- “Its headings fit no export the tool knows.”
- “Headings: Customer, Day, What we did, Spoke to, Their job, Remarks.”
- “The AI sees the headings only, never the data.”

On the Mac, where the key is, press **Ask AI how to read it** (the cost is on the button; a live call, well under a cent). The proposal is the AI's own, so it is not written here: the page lists each heading with what the AI reads it as, and code has already checked it. Leave **Read it this way** ticked and press **Add to the list**. When each heading is given to its own column, the rules read 3 rows of the sheet and refuse 1, because its date is written the other way round. The AI does not change that. The page then shows:

- “activities · 3 rows, 1 not used”
- “The date "11/14/2026" is not YYYY-MM-DD. That row was not used.”
- “HubSpot meetings.csv and My call log.csv were added: 2 tables read, 4 rows used. 1 row was not used. Review date moved from November 11 to November 13, 2026 because of the records added.”
- “Oak Line Bank moved from Identified — aware to Discovery.”

On a computer without the key the page says "The AI can propose how to read it, but no key is on this computer." and **Add to the list** adds only what the rules read. A file whose first row is data and not headings is never sent anywhere: the page asks for a row of headings.

## If they ask: is the money working?

Not part of the three minutes. After the package of Week 3, still signed in as Daniel.

**Do.** In the menu at the top, choose **For the partners**. Under the table, press **Proposal · 3**. A box opens over the page.

**Say.** "This is the page Daniel opens when a partner asks if the money is working. Of his 30 companies, 4 are signed and 1 more has said yes. Across the whole practice, 21 are signed. The goal was 12. The period is a choice: the last 6 months, the last 12 months, or since the launch. In the last 6 months ABC Corp moved to Verbal win and South Line Bank to Proposal, and one company went quiet. Every count opens in a box: these are the 3 companies at Proposal, each with its next step. Below that is every marketing program: what it cost, how many companies it touched, how many of those moved forward, and the verdict. These are counts of what happened."

**The page shows.**

- “4 of your 30 companies are signed.”
- “1 more has said yes and is not yet signed.”
- “The whole practice: 21 companies are signed. The goal was 12 signed engagements by May 12, 2026, from a $1.2 million marketing budget.”
- “Counted from May 12, 2026, the review date closest to 6 months before November 30, 2026.”
- “ABC Corp moved from Discovery to Verbal win on November 27.”
- “South Line Bank moved from Discovery to Proposal on November 19.”
- “Hart & Voss Logistics went quiet (Stalled) by November 16. It was at Identified — interested.”
- “Proposal: 3 companies”
- “South Line Bank is at Proposal. Next step: Follow up on the proposal.”
- “What the marketing programs did, for the whole practice”
- “Review date moved from November 11 to November 30, 2026 because of the records added.”

If they ask what was spent on one company: on the same page, open **Marketing spend by company**. Each of Daniel's companies has its share of the programs' budgets, the largest first. A company's name opens its page; there, under **Background and proof**, the tab **Marketing spend** lists the programs behind the figure. Say it as it is: the files hold one budget for each program, not a cost for each company, so the figure is an estimate by one written rule. A program's budget is shared equally among the companies it reached. It shows where the money went. It does not say the money caused a sale.

If they ask for a number that is not there, such as what the open pursuits will bring in: the tool counts what happened and does not guess what will. That was agreed with the partner.

## After the demo

At the foot of the Today page, open **Start again**, press **Take every added file off the list**, then **Yes, take them all off**. That removes the data packages and the note in one step. The list is the demonstration alone again.

## If someone asks what is not real

- The companies and the records are synthetic.
- The data comes from CSV and Excel files. It is not a live connection to the firm's systems.
- The sign-in is for the demonstration. It is not real security.
- Tone is a reading of the words. It is not evidence, and no rule uses it.
