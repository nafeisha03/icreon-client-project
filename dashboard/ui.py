"""The look of the dashboard: one style sheet and small HTML pieces, in the partner page's design.

Presentation only. Every word and number shown comes from the database the rules wrote.
"""

from __future__ import annotations

import html
import re
from datetime import date

STAGE_ORDER = [
    "Target", "Aware", "Interested", "Qualified Lead", "Active Conversation",
    "Proposal / RFP", "Verbal Commitment", "Signed Agreement", "Stalled", "Lost",
]
# One blue ramp, light to dark along the pursuit. Stalled and Lost are grey: they are not further along.
STAGE_COLORS = {
    "Target": "#d3e1ee", "Aware": "#b9cfe3", "Interested": "#9cbbd7", "Qualified Lead": "#7aa3c8",
    "Active Conversation": "#5a89b5", "Proposal / RFP": "#3f6f9d", "Verbal Commitment": "#2a567f",
    "Signed Agreement": "#123450", "Stalled": "#aab2bd", "Lost": "#6b7482",
}
LIGHT_STAGES = {"Target", "Aware", "Interested", "Qualified Lead", "Stalled"}
TREND_LOOK = {"Progressing": ("good", "▲"), "Steady": ("steady", "▶"), "Slowing": ("warn", "▼"), "Stalled": ("bad", "■"), "Unclear": ("", "?")}
ATTENTION_LOOK = {"Act now": "bad", "Push": "warn", "Find out": "steady", "Nurture": "", "Reduce spend": "", "Won": "good"}
CONFIDENCE_DOTS = {"High": 3, "Medium": 2, "Low": 1, "Insufficient evidence": 0}
ATTENTION_ORDER = ["Act now", "Push", "Find out", "Nurture", "Reduce spend", "Won"]

CSS = """
<style>
:root {
  --ch-ink: #1a2230; --ch-muted: #5f6b7a; --ch-faint: #8a94a3; --ch-line: #d8dde3; --ch-line-soft: #e8ecef;
  --ch-surface: #ffffff; --ch-blue: #1e4a6e; --ch-blue-deep: #123450; --ch-blue-tint: #e6eef5;
  --ch-good: #1e7a4a; --ch-good-tint: #e3f1e9; --ch-warn: #a6650f; --ch-warn-tint: #f7ecd9;
  --ch-bad: #b4432f; --ch-bad-tint: #f7e4e0; --ch-steady-tint: #e4edf7; --ch-neutral-tint: #eceef1;
  /* Two faces of one family, both shipped with the dashboard, so the page looks the same with no internet:
     the serif for what is read first (the firm, a page's title, the step, a count), the sans for everything else. */
  --ch-serif: "Source Serif Pro", "Iowan Old Style", Charter, Georgia, serif;
  /* One spacing scale. Things that belong together sit one or two steps apart; a new group starts five or six apart. */
  --ch-1: 4px; --ch-2: 8px; --ch-3: 12px; --ch-4: 16px; --ch-5: 24px; --ch-6: 36px;
  /* Paper and ink. The page is a shade deeper than a sheet, so a white sheet lifts without a heavy border.
     Light comes from above: a sheet has a bright top edge and a soft shadow under it; ink is a little lighter at the top. */
  --ch-paper: #f0f2ef; --ch-edge: #dde2e6;
  --ch-lift: inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 1px 2px rgba(18, 52, 80, 0.06), 0 10px 20px -14px rgba(18, 52, 80, 0.28);
  --ch-navy: linear-gradient(180deg, #18435f 0%, #123450 48%, #0f2e47 100%);
  --ch-navy-lift: inset 0 1px 0 rgba(255, 255, 255, 0.14), 0 1px 2px rgba(15, 46, 71, 0.3), 0 16px 26px -18px rgba(15, 46, 71, 0.6);
}
[data-testid="stApp"] {
  background-color: var(--ch-paper);
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix values='0 0 0 0 0.1 0 0 0 0 0.14 0 0 0 0 0.18 0 0 0 0.055 0'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
}
[data-testid="stSidebar"] { border-right: 1px solid var(--ch-edge); }
/* Numbers inside a sentence sit like letters; numbers that are counted or compared keep one width each. */
[data-testid="stMain"], [data-testid="stSidebar"], [data-testid="stDialog"] { font-variant-numeric: proportional-nums; }
.ch-tile .big, .ch-kind, .ch-kind-h .n, .ch-comp .pts, .ch-score b, .ch-facts .n, table { font-variant-numeric: lining-nums tabular-nums; }
.block-container { padding-top: 3.2rem; max-width: 1240px; }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stMain"] [data-testid="stToggle"] { margin-top: 1.9rem; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { line-height: 1.45; }
/* The thin line at the very top of the window is the firm's ink, not the framework's colours. */
[data-testid="stDecoration"] { background-image: none; background-color: var(--ch-blue-deep); height: 3px; }
.ch-brand { display: flex; align-items: baseline; gap: 2px 12px; flex-wrap: wrap; margin: 0 0 var(--ch-5); padding: 0 0 var(--ch-3); border-bottom: 1px solid var(--ch-edge); }
.ch-brand .firm { font-family: var(--ch-serif); font-weight: 600; font-size: 21px; letter-spacing: -0.005em; color: var(--ch-blue-deep); }
[data-testid="stHeading"] h1, [data-testid="stHeading"] h2, [data-testid="stHeading"] h3, [data-testid="stDialog"] h2,
[data-testid="stMarkdownContainer"] > [data-testid="stHeadingWithActionElements"] > h1, [data-testid="stMarkdownContainer"] > [data-testid="stHeadingWithActionElements"] > h2,
[data-testid="stMarkdownContainer"] > [data-testid="stHeadingWithActionElements"] > h3, [data-testid="stMarkdownContainer"] > [data-testid="stHeadingWithActionElements"] > h4 { font-family: var(--ch-serif); font-weight: 600; letter-spacing: -0.012em; }
.ch-brand .line { color: var(--ch-muted); font-size: 14px; }
.ch-card { background: var(--ch-surface); border: 1px solid var(--ch-edge); border-radius: 6px; padding: 16px 18px; margin: 0 0 14px; box-shadow: var(--ch-lift); }
[data-testid="stExpander"] details { background: var(--ch-surface); border-color: var(--ch-edge); box-shadow: var(--ch-lift); }
.ch-card h3 { font-size: 16px; font-weight: 600; margin: 0 0 10px; padding: 0; }
.ch-card p { margin: 0 0 6px; }
.ch-note { color: var(--ch-muted); font-size: 13px; }
.ch-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; margin: 0 0 var(--ch-2); }
.ch-lede { color: var(--ch-muted); font-size: 16px; margin: 0 0 var(--ch-3); }
.ch-head h2 { font-family: var(--ch-serif); font-size: 40px; font-weight: 600; line-height: 1.1; margin: 0; padding: 0; letter-spacing: -0.02em; }
.ch-chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.ch-chip { display: inline-flex; align-items: center; gap: 5px; border-radius: 999px; padding: 2px 10px 2px 8px; font-size: 13px; line-height: 1.5; white-space: nowrap; background: var(--ch-neutral-tint); color: var(--ch-ink); }
.ch-chip .g { font-size: 10px; }
.ch-chip.good { background: var(--ch-good-tint); color: #145a36; }
.ch-chip.warn { background: var(--ch-warn-tint); color: #7a4a08; }
.ch-chip.bad { background: var(--ch-bad-tint); color: #8a3021; }
.ch-chip.steady { background: var(--ch-steady-tint); color: #2b4f78; }
.ch-chip.blue { background: var(--ch-blue-tint); color: var(--ch-blue-deep); }
.ch-chip.outline { background: transparent; border: 1px solid var(--ch-line); color: var(--ch-muted); }
.ch-chip.files { background: #efe7fb; color: #4b2a7a; }
.ch-dots { letter-spacing: 1px; font-size: 10px; color: var(--ch-blue); }
.ch-dots .off { color: #c9d0d8; }
.ch-hero { background: var(--ch-blue-deep); background-image: var(--ch-navy); box-shadow: var(--ch-navy-lift); color: #f3f6f9; border-radius: 6px; padding: 22px 26px; margin: 0 0 14px; display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); gap: 10px 32px; }
.ch-hero .label { font-size: 15.5px; line-height: 1.3; color: #a9bfd3; margin: 0 0 6px; font-variant-caps: all-small-caps; letter-spacing: 0.055em; }
.ch-hero .action { font-family: var(--ch-serif); font-size: 28px; font-weight: 600; line-height: 1.2; letter-spacing: -0.012em; margin: 0 0 10px; color: #fff; }
.ch-hero .who { font-size: 15px; color: #dbe5ee; margin: 0; }
.ch-hero .who b { color: #fff; font-weight: 600; }
.ch-hero .why { color: #dbe5ee; font-size: 15px; line-height: 1.55; align-self: end; margin: 0; }
.ch-ask { border-left: 4px solid var(--ch-warn); }
.ch-ask ul { margin: 0; padding-left: 0; list-style: none; }
.ch-ask li { padding: 5px 0 5px 26px; position: relative; font-size: 15.5px; }
.ch-ask li::before { content: "?"; position: absolute; left: 0; top: 5px; width: 18px; height: 18px; border-radius: 50%; background: var(--ch-warn-tint); color: #7a4a08; font-size: 12px; font-weight: 700; display: flex; align-items: center; justify-content: center; }
.ch-ai { border-left: 4px solid #c99a3d; }
.ch-files { border-left: 4px solid #7a54b8; }
.ch-ref { display: inline-block; min-width: 17px; padding: 0 4px; margin-left: 2px; border-radius: 9px; background: var(--ch-warn-tint); color: #7a4a08; font-size: 11.5px; font-weight: 600; text-align: center; vertical-align: 2px; }
.ch-sources { margin: 0; padding-left: 22px; font-size: 14px; }
.ch-sources li { padding: 2px 0; }
.ch-sources summary { cursor: pointer; }
.ch-row { margin: 6px 0 8px; padding: 8px 12px; background: #fbf7ee; border-radius: 4px; }
.ch-row .ch-facts li { padding: 2px 0; font-size: 13px; }
.ch-row .ch-facts .n { display: inline-block; min-width: 130px; }
.ch-days .ch-day { margin: 0 0 4px; }
.ch-days .ch-day > summary { cursor: pointer; padding: 4px 0; font-size: 15px; }
.ch-days .ch-sources { list-style: none; padding-left: 4px; }
.ch-written { border-left: 4px solid #0f6e7a; }
.ch-written p { margin: 8px 0 0; }
.ch-written .ch-facts li { font-size: 15px; }
.ch-files .ch-facts li { font-size: 15px; line-height: 1.5; }
.ch-ai .label { color: #7a4a08; font-family: var(--ch-serif); font-style: italic; font-size: 16.5px; line-height: 1.4; margin-bottom: 10px; }
.ch-ai ul { margin: 6px 0 0; padding-left: 18px; }
.ch-tone ul { list-style: none; margin: 8px 0 0; padding: 0; }
.ch-tone li { padding: 7px 0; border-top: 1px solid var(--ch-line-soft); margin: 0; }
.ch-tone .when { display: block; color: var(--ch-muted); font-size: 13px; margin-bottom: 2px; }
.ch-tone b.pos { color: var(--ch-good); font-weight: 600; }
.ch-tone b.neg { color: var(--ch-bad); font-weight: 600; }
.ch-score { display: flex; align-items: baseline; gap: 10px; margin: 0 0 8px; }
.ch-score b { font-family: var(--ch-serif); font-size: 32px; font-weight: 600; font-variant-numeric: lining-nums tabular-nums; }
.ch-score span { color: var(--ch-muted); }
.ch-comp { list-style: none; margin: 0; padding: 0; }
.ch-comp li { display: grid; grid-template-columns: 40px 1fr; gap: 10px; align-items: center; padding: 5px 0; border-bottom: 1px solid var(--ch-line-soft); margin: 0; }
.ch-comp li:last-child { border-bottom: 0; }
.ch-comp .pts { font-weight: 650; text-align: right; color: var(--ch-blue-deep); }
.ch-comp .pts.neg { color: var(--ch-bad); }
.ch-comp .bar { display: block; height: 4px; background: var(--ch-line-soft); border-radius: 2px; margin-top: 4px; }
.ch-comp .bar i { display: block; height: 100%; background: var(--ch-blue); border-radius: 2px; }
.ch-people { list-style: none; margin: 0; padding: 0; }
.ch-people li { padding: 6px 0; border-bottom: 1px solid var(--ch-line-soft); display: flex; flex-wrap: wrap; gap: 2px 10px; align-items: baseline; margin: 0; }
.ch-people li:last-child { border-bottom: 0; }
.ch-people span { color: var(--ch-muted); }
.ch-tag { display: inline-block; border-radius: 4px; padding: 0 6px; font-size: 12px; background: var(--ch-neutral-tint); color: var(--ch-muted); }
.ch-tag.warn { background: var(--ch-bad-tint); color: #8a3021; }
.ch-tag.ai { background: var(--ch-warn-tint); color: #7a4a08; }
.ch-tag.claim { background: var(--ch-blue-tint); color: var(--ch-blue-deep); }
.ch-tag.files { background: #efe7fb; color: #4b2a7a; }
.ch-timeline { list-style: none; margin: 0; padding: 0 0 0 18px; position: relative; }
.ch-timeline::before { content: ""; position: absolute; left: 4px; top: 6px; bottom: 6px; width: 2px; background: var(--ch-line); }
.ch-timeline li { position: relative; padding: 0 0 10px; margin: 0; }
.ch-timeline li::before { content: ""; position: absolute; left: -18px; top: 6px; width: 9px; height: 9px; border-radius: 50%; background: #fff; border: 2px solid var(--ch-blue); }
.ch-timeline li.ai::before { border-color: var(--ch-warn); }
.ch-timeline .when { color: var(--ch-muted); font-size: 13px; display: block; }
.ch-trace .part { padding: 10px 0; border-top: 1px solid var(--ch-line-soft); }
.ch-trace .part:first-of-type { border-top: 0; }
.ch-trace h4 { font-size: 15px; font-weight: 600; margin: 0 0 2px; padding: 0; }
.ch-trace .rule { color: var(--ch-muted); margin: 0 0 6px; font-size: 14px; }
.ch-trace .rec { margin: 2px 0; font-size: 14.5px; }
.ch-trace .rec .when { color: var(--ch-muted); }
.ch-trace details { margin: 4px 0 0; font-size: 13px; color: var(--ch-muted); }
.ch-trace details summary { cursor: pointer; color: var(--ch-blue); }
.ch-trace details p { margin: 2px 0; }
.ch-facts { list-style: none; margin: 0; padding: 0; }
.ch-facts li { padding: 4px 0; border-bottom: 1px solid var(--ch-line-soft); margin: 0; }
.ch-facts li:last-child { border-bottom: 0; }
.ch-facts .n { color: var(--ch-muted); font-size: 13px; }
.ch-tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: var(--ch-3); margin: 0 0 var(--ch-4); }
.ch-tiles.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
@media (max-width: 900px) { .ch-tiles.four { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.ch-tile { background: var(--ch-surface); border: 1px solid var(--ch-edge); border-radius: 6px; padding: 14px 16px; box-shadow: var(--ch-lift); }
.ch-tile .label { color: var(--ch-muted); font-size: 13px; margin: 0 0 4px; display: flex; justify-content: space-between; gap: 8px; }
.ch-tile .big { font-family: var(--ch-serif); font-size: 32px; font-weight: 600; line-height: 1.15; font-variant-numeric: lining-nums tabular-nums; margin: 0 0 4px; color: var(--ch-ink); }
.ch-tile .value { font-size: 14px; margin: 0; }
.ch-tile .detail { color: var(--ch-faint); font-size: 12px; margin: 6px 0 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.ch-tile .ch-tag { white-space: nowrap; align-self: flex-start; }
.ch-kind { display: inline-block; border-radius: 999px; padding: 1px 10px; margin: 2px 6px 2px 0; font-size: 13px; font-weight: 600; color: #fff; background: #6b7482; white-space: nowrap; }
.ch-stage-n { display: inline-flex; align-items: center; gap: 5px; margin: 2px 10px 2px 0; font-size: 13px; color: #1a2230; white-space: nowrap; }
.ch-stage-n i { width: 9px; height: 9px; border-radius: 2px; }
.ch-both { display: block; margin-top: 4px; font-size: 13px; color: #5f6b7a; }
.ch-kind-h { display: flex; align-items: center; gap: 10px; font-family: var(--ch-serif); font-size: 24px; font-weight: 600; letter-spacing: -0.012em; margin: var(--ch-6) 0 var(--ch-1); padding: 0 0 6px; color: #1a2230; border-bottom: 3px solid #d8dde3; }
.ch-kind-h .n { margin-left: auto; font-size: 13px; font-weight: 600; color: #fff; background: #6b7482; border-radius: 999px; padding: 1px 10px; }
.ch-kind-line { color: var(--ch-muted); font-size: 13.5px; margin: 0 0 10px; }
/* The week at a glance: one mark for each company, in the colour of what it needs. Marks are all one size, so a
   longer group is more companies and nothing else. The marks draw in once, left to right, when the week changes. */
.ch-week { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: flex-start; margin: 0 0 var(--ch-5); }
.ch-week .g { display: flex; flex-direction: column; gap: 6px; flex: 0 0 auto; }
.ch-week .m { display: flex; gap: 3px; }
.ch-week .m i { display: block; flex: 0 0 auto; width: 22px; height: 36px; border-radius: 3px; box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3), 0 1px 2px rgba(18, 52, 80, 0.28); transform-origin: 50% 100%; animation: ch-rise 0.42s cubic-bezier(0.2, 0.7, 0.2, 1) backwards; }
.ch-week .m i.hold { opacity: 0.24; }
.ch-week .m i:hover { outline: 2px solid var(--ch-ink); outline-offset: 1px; }
.ch-week .g span { font-size: 13px; font-weight: 600; line-height: 1.2; }
@keyframes ch-rise { from { transform: scaleY(0.12); opacity: 0; } }
@media (max-width: 1100px) { .ch-week .m i { width: 14px; height: 30px; } }
@media (max-width: 640px) { .ch-week { gap: 8px; } .ch-week .m { gap: 2px; } .ch-week .m i { width: 7px; height: 26px; border-radius: 2px; } }
@media (prefers-reduced-motion: reduce) { .ch-week .m i { animation: none; } }
/* The sign-in screen: the four answers the tool gives, beside the form. */
.ch-four { background: var(--ch-blue-deep); background-image: var(--ch-navy); box-shadow: var(--ch-navy-lift); color: #fff; border-radius: 6px; padding: 30px 36px 28px; }
.ch-four .lead, .ch-four .foot { color: #a9bfd3; font-size: 15px; margin: 0; }
.ch-four ul { list-style: none; margin: 14px 0 16px; padding: 0; }
.ch-four li { font-family: var(--ch-serif); font-size: 30px; font-weight: 600; line-height: 1.2; letter-spacing: -0.015em; margin: 0; padding: 13px 0; border-top: 1px solid rgba(255, 255, 255, 0.16); }
.ch-four li:last-child { border-bottom: 1px solid rgba(255, 255, 255, 0.16); }
@media (max-width: 860px) { .ch-four { padding: 22px 22px 20px; } .ch-four li { font-size: 23px; padding: 10px 0; } }
.ch-kinded { border-left-width: 5px; border-left-style: solid; }
/* a card that shares a row with its Open button: no space of its own under it, so the two sit on one centre line */
.ch-rowc > * { margin: 0 !important; }
[data-testid="stMarkdownContainer"]:has(> .ch-rowc) { margin-bottom: 0; }
.st-key-act_call button, .st-key-act_ask button, .st-key-act_write button, .st-key-act_notes button { min-height: 58px; font-size: 17px; font-weight: 600; border-radius: 8px; }
.st-key-act_call button p, .st-key-act_ask button p, .st-key-act_write button p, .st-key-act_notes button p { font-size: 17px; font-weight: 600; }
.st-key-ask_question input { font-size: 17px; height: 50px; padding: 0 14px; }
[data-testid="stForm"] [data-testid="stFormSubmitButton"] button { min-height: 50px; font-weight: 600; }
[data-testid="stForm"] { padding: 0; border: 0; }
[class*="st-key-ask_offered_"] button { justify-content: flex-start; text-align: left; min-height: 44px; }
[class*="st-key-monday-open-"] button, [class*="st-key-partners-open-"] button, [class*="st-key-partners-box-"] button { min-height: 42px; font-weight: 600; }
[class*="st-key-partners_stage-"] button, [class*="st-key-partners_program-"] button { min-height: 44px; }
[data-testid="stDialog"] [role="dialog"] { border-radius: 10px; box-shadow: 0 1px 0 rgba(255, 255, 255, 0.9) inset, 0 30px 60px -20px rgba(15, 46, 71, 0.55); }
/* A box over the page: the page behind it is seen through frosted glass, so it stays there and stops asking to be read. */
[data-testid="stDialog"] { -webkit-backdrop-filter: blur(7px) saturate(1.15); backdrop-filter: blur(7px) saturate(1.15); }
[data-testid="stDialog"] > div { background-color: rgba(18, 52, 80, 0.26); }
/* A button stands out of the page: bright along its top edge, a short shadow under it. A field is pressed in: shaded along its top edge. */
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] { background-image: linear-gradient(180deg, rgba(255, 255, 255, 0.12), rgba(255, 255, 255, 0) 50%, rgba(0, 0, 0, 0.1)); box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.22), 0 1px 2px rgba(15, 46, 71, 0.4); }
[data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-secondaryFormSubmit"] { background-color: var(--ch-surface); border-color: #cfd6dc; box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 1px 2px rgba(18, 52, 80, 0.1); }
[data-testid="stBaseButton-primary"]:active, [data-testid="stBaseButton-secondary"]:active { box-shadow: inset 0 2px 3px rgba(15, 46, 71, 0.28); }
[data-testid="stBaseButton-secondary"]:disabled, [data-testid="stBaseButton-primary"]:disabled { box-shadow: none; background-image: none; background-color: transparent; }
[data-testid="stDialog"] [role="dialog"] > div:first-child { font-family: var(--ch-serif) !important; font-weight: 600; letter-spacing: -0.012em; }
[data-testid="stTextInputRootElement"], [data-baseweb="textarea"], [data-baseweb="select"] > div, [data-testid="stDateInput"] [data-baseweb="input"] { background-color: var(--ch-surface); border-color: #cfd6dc; box-shadow: inset 0 1px 2px rgba(18, 52, 80, 0.13); }
[data-testid="stTextInputRootElement"] *, [data-baseweb="textarea"] *, [data-testid="stDateInput"] [data-baseweb="input"] * { background-color: transparent; }
[data-testid="stTextInputRootElement"]:focus-within, [data-baseweb="textarea"]:focus-within, [data-baseweb="select"] > div:focus-within, [data-testid="stDateInput"] [data-baseweb="input"]:focus-within { border-color: var(--ch-blue); }
:focus-visible { outline: 2px solid var(--ch-blue); outline-offset: 2px; }
/* The sidebar. Who is signed in, with a quiet way out that does not look like one of the page's actions. */
.st-key-sign_out button { border: 0; background: transparent; box-shadow: none; min-height: 0; padding: 2px 0; color: var(--ch-blue); float: right; }
.st-key-sign_out button p { font-size: 14px; text-decoration: underline; text-underline-offset: 3px; text-decoration-color: rgba(30, 74, 110, 0.35); }
.st-key-sign_out button:hover p { text-decoration-color: currentColor; }
.st-key-sign_out button:active { box-shadow: none; }
/* The pages are a menu, not a set of round marks to tick: the open page is a white tab with the firm's ink on its edge. */
.st-key-page [role="radiogroup"] { gap: 3px; width: 100%; }
.st-key-page [role="radiogroup"] > label { width: 100%; margin: 0; padding: 9px 12px 9px 13px; border-radius: 6px; border-left: 3px solid transparent; cursor: pointer; }
.st-key-page [role="radiogroup"] > label > div:first-child { display: none; }
.st-key-page [role="radiogroup"] > label p { font-size: 15.5px; color: var(--ch-ink); }
.st-key-page [role="radiogroup"] > label:hover { background: rgba(18, 52, 80, 0.06); }
.st-key-page [role="radiogroup"] > label:has(input:checked) { background: var(--ch-surface); border-left-color: var(--ch-blue-deep); box-shadow: var(--ch-lift); }
.st-key-page [role="radiogroup"] > label:has(input:checked) p { font-weight: 600; color: var(--ch-blue-deep); }
.st-key-page [role="radiogroup"] > label:has(input:focus-visible) { outline: 2px solid var(--ch-blue); outline-offset: 1px; }
/* The Pipeline table. Every column is on the page at once and words wrap inside their column, so nothing is cut off
   and nothing scrolls sideways. Each company is one sheet with its Open button; the headings sit on the same grid.
   Each column has a least width its words need (they add up to 772px with the gaps); where a row is narrower than
   that, the company becomes a small sheet of its own, with each value under its heading. */
.ch-pwrap { container-type: inline-size; container-name: prow; }
.ch-pheadw { width: calc((100% - 1rem) * 0.875); }
.ch-prow { display: grid; gap: 4px 12px; align-items: center; padding: 11px 14px; font-size: 14px; line-height: 1.4; }
.ch-prow.c8 { grid-template-columns: minmax(112px, 1.5fr) minmax(92px, 1.15fr) minmax(60px, 0.8fr) minmax(74px, 0.9fr) minmax(62px, 0.75fr) minmax(58px, 0.75fr) minmax(72px, 0.95fr) minmax(130px, 2fr); }
.ch-prow.c9 { grid-template-columns: minmax(112px, 1.5fr) minmax(92px, 1.15fr) minmax(60px, 0.8fr) minmax(74px, 0.9fr) minmax(62px, 0.75fr) minmax(58px, 0.75fr) minmax(72px, 0.95fr) minmax(130px, 2fr) minmax(90px, 1fr); }
.ch-prow.c10 { grid-template-columns: minmax(112px, 1.5fr) minmax(92px, 1.15fr) minmax(60px, 0.8fr) minmax(74px, 0.9fr) minmax(62px, 0.75fr) minmax(58px, 0.75fr) minmax(72px, 0.95fr) minmax(130px, 2fr) minmax(90px, 1fr) minmax(70px, 0.8fr); }
.ch-prow .c { min-width: 0; overflow-wrap: break-word; }
.ch-prow .name { font-size: 15px; font-weight: 600; color: var(--ch-ink); }
.ch-prow .dot { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 6px; }
.ch-prow .pts { display: flex; align-items: center; gap: 7px; }
.ch-prow .pts b { min-width: 18px; text-align: right; font-weight: 600; font-variant-numeric: lining-nums tabular-nums; }
.ch-prow .pts .bar { flex: 1 1 auto; height: 4px; border-radius: 2px; background: var(--ch-line-soft); }
.ch-prow .pts .bar i { display: block; height: 100%; border-radius: 2px; background: var(--ch-blue); }
.ch-prow .t.good, .ch-prow .a.good { color: #145a36; }
.ch-prow .t.warn, .ch-prow .a.warn { color: #7a4a08; }
.ch-prow .t.bad, .ch-prow .a.bad { color: #8a3021; }
.ch-prow .t.steady, .ch-prow .a.steady { color: #2b4f78; }
.ch-prow .a { font-weight: 600; }
.ch-phead { padding-top: 0; padding-bottom: 0; color: var(--ch-muted); font-size: 12.5px; align-items: end; }
.ch-phead .c[title] { text-decoration: underline dotted; text-underline-offset: 3px; cursor: help; }
[class*="st-key-pipeline-open-"] button { min-height: 42px; font-weight: 600; }
@container prow (max-width: 771px) {
  .ch-phead.c8 { display: none; }
  .ch-prow.c8 { grid-template-columns: 1fr 1fr; align-items: start; gap: 8px 14px; }
  .ch-prow.c8 .c[data-l]::before { content: attr(data-l); display: block; font-size: 12px; font-weight: 400; color: var(--ch-faint); }
  .ch-prow.c8 .c[data-l="Company"], .ch-prow.c8 .c.wide { grid-column: 1 / -1; }
  .ch-prow.c8 .c[data-l="Company"]::before { content: none; }
}
@container prow (max-width: 873px) {
  .ch-phead.c9 { display: none; }
  .ch-prow.c9 { grid-template-columns: 1fr 1fr; align-items: start; gap: 8px 14px; }
  .ch-prow.c9 .c[data-l]::before { content: attr(data-l); display: block; font-size: 12px; font-weight: 400; color: var(--ch-faint); }
  .ch-prow.c9 .c[data-l="Company"], .ch-prow.c9 .c.wide { grid-column: 1 / -1; }
  .ch-prow.c9 .c[data-l="Company"]::before { content: none; }
}
@container prow (max-width: 955px) {
  .ch-phead.c10 { display: none; }
  .ch-prow.c10 { grid-template-columns: 1fr 1fr; align-items: start; gap: 8px 14px; }
  .ch-prow.c10 .c[data-l]::before { content: attr(data-l); display: block; font-size: 12px; font-weight: 400; color: var(--ch-faint); }
  .ch-prow.c10 .c[data-l="Company"], .ch-prow.c10 .c.wide { grid-column: 1 / -1; }
  .ch-prow.c10 .c[data-l="Company"]::before { content: none; }
}
[class*="st-key-write_back_text_"] textarea { font-size: 16.5px; line-height: 1.5; }
.ch-more { margin: 4px 0 0 26px; font-size: 14px; }
.ch-more summary { cursor: pointer; color: var(--ch-blue); }
.ch-more ul { margin-top: 4px; }
.ch-sent { position: relative; font-size: 16.5px; line-height: 1.55; margin: 0 0 8px; }
.ch-cites { display: inline-flex; flex-wrap: wrap; gap: 3px; vertical-align: 2px; }
.ch-cite { display: block; }
.ch-cite > summary { display: block; list-style: none; cursor: pointer; min-width: 20px; padding: 0 5px; border-radius: 10px; background: var(--ch-warn-tint); color: #7a4a08; font-size: 12px; line-height: 18px; font-weight: 700; text-align: center; text-decoration: underline; }
.ch-cite > summary::-webkit-details-marker { display: none; }
.ch-cite[open] > summary { background: #7a4a08; color: #fff; }
.ch-cite > .ch-pop { position: absolute; left: 0; right: 0; top: 100%; z-index: 60; max-width: 620px; background: #fff; border: 1px solid var(--ch-line); border-radius: 8px; box-shadow: 0 8px 28px rgba(18, 52, 80, 0.18); padding: 12px 14px; font-size: 14px; line-height: 1.45; max-height: 230px; overflow-y: auto; }
.ch-pop p { margin: 0 0 4px; }
.ch-pop .ch-facts li { padding: 2px 0; font-size: 13px; }
.ch-pop .ch-facts .n { display: inline-block; min-width: 130px; }
.ch-drafted { margin: 10px 0 0 !important; }
.ch-srcs { margin: 8px 0 0; font-size: 14px; }
.ch-srcs > summary { cursor: pointer; color: var(--ch-blue); }
.ch-srcs .ch-note { margin: 6px 0; }
.ch-chart svg { width: 100%; height: auto; display: block; }
.ch-chart text { font-family: inherit; }
.ch-chart figcaption { color: var(--ch-muted); font-size: 13px; margin-top: 6px; }
.ch-stagebar { display: flex; gap: 2px; height: 26px; border-radius: 4px; overflow: hidden; margin: 2px 0 6px; }
.ch-stagebar span { display: flex; align-items: center; justify-content: center; color: #fff; font-size: 12px; font-weight: 600; min-width: 2px; overflow: hidden; }
.ch-stagebar span.light { color: var(--ch-ink); }
.ch-legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 13px; color: var(--ch-muted); margin: 0 0 10px; }
.ch-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: -1px; }
.ch-legend b { color: var(--ch-ink); font-weight: 600; }
@media (max-width: 860px) { .ch-hero { grid-template-columns: 1fr; } .ch-head h2 { font-size: 29px; } .ch-hero .action { font-size: 24px; } }
</style>
"""

_CODE_PREFIX = re.compile(r"^(Known|Inferred|Unknown)(\s*\([^)]*\))?\.\s*")


def esc(value) -> str:
    """Escape for HTML and keep dollar amounts as text (Streamlit reads $...$ as maths)."""
    return html.escape("" if value is None else str(value)).replace("$", "&#36;")


def plain(text: str | None) -> str:
    """A rule sentence without its Known / Inferred (CODE) / Unknown (CODE) prefix."""
    return _CODE_PREFIX.sub("", text or "").strip()


def kind_of(text: str | None) -> str:
    match = _CODE_PREFIX.match(text or "")
    return match.group(1) if match else ""


def long_date(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        day = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    return f"{day.strftime('%B')} {day.day}, {day.year}"


def short_date(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        day = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    return f"{day.strftime('%b')} {day.day}, {day.year}"


def stage_chip(stage: str, label: str) -> str:
    color = STAGE_COLORS.get(stage, "#eceef1")
    light = stage in LIGHT_STAGES or stage not in STAGE_COLORS
    ink = "#1a2230" if light else "#ffffff"
    return f'<span class="ch-chip" style="background:{color};color:{ink}">{esc(label)}</span>'


def trend_chip(trend: str | None) -> str:
    look, glyph = TREND_LOOK.get(trend or "", ("", "·"))
    return f'<span class="ch-chip {look}"><span class="g">{glyph}</span>{esc(trend or "No trend")}</span>'


def confidence_chip(confidence: str | None) -> str:
    n = CONFIDENCE_DOTS.get(confidence or "", 0)
    dots = "●" * n + f'<span class="off">{"●" * (3 - n)}</span>'
    return f'<span class="ch-chip"><span class="ch-dots">{dots}</span>{esc(confidence or "")} confidence</span>' if confidence != "Insufficient evidence" else f'<span class="ch-chip outline"><span class="ch-dots">{dots}</span>Insufficient evidence</span>'


def attention_chip(attention: str | None) -> str:
    return f'<span class="ch-chip {ATTENTION_LOOK.get(attention or "", "")}">{esc(attention or "")}</span>'


TONE_LOOK = {"Positive": "good", "Negative": "bad", "Mixed": "warn", "Neutral": ""}
TONE_GLYPH = {"Warming": "▲", "Cooling": "▼", "Steady": "▶"}


def tone_words(tone: dict | None) -> str:
    """Plain words for a table cell: 'Positive · cooling', or a dash when there is too little to say."""
    if not tone or not tone.get("direction"):
        return "—"
    return f"{tone['tone']} · {tone['direction'].lower()}"


def tone_chip(tone: dict | None) -> str:
    if not tone or not tone.get("direction"):
        return ""
    look = "warn" if tone["direction"] == "Cooling" and tone["tone"] != "Negative" else TONE_LOOK.get(tone["tone"], "")
    glyph = TONE_GLYPH.get(tone["direction"], "")
    return f'<span class="ch-chip {look}" title="A reading of the words, not evidence"><span class="g">{glyph}</span>Tone: {esc(tone["tone"].lower())}, {esc(tone["direction"].lower())}</span>'


def tone_line(text: dict, labels: dict) -> str:
    """One text behind the tone: when, who wrote it, how it was read, and the words that were counted."""
    body = esc(text["body"])
    for side, cls in (("negative", "neg"), ("positive", "pos")):
        for phrase in sorted({p[4:] if p.startswith("not ") else p for p in text[side]}, key=len, reverse=True):
            body = re.sub(rf"(?i)(?<![\w>])({re.escape(esc(phrase))})(?![\w<])", rf'<b class="{cls}">\1</b>', body)
    who = labels.get(text["source"], text["source"])
    person = ", ".join(part for part in (text.get("person_name"), text.get("role")) if part)
    by = f"{esc(who)}" + (f" ({esc(person)})" if person and text["source"] == "client_reply" else "")
    probable = ' <span class="ch-tag warn">probable match</span>' if text.get("probable") else ""
    tag = f'<span class="ch-tag {"ai" if text["tone"] in ("Negative", "Mixed") else "claim" if text["tone"] == "Positive" else ""}">{esc(text["tone"])}</span>'
    return f'<li><span class="when">{esc(long_date(text["occurred_at"]))} · {by} {tag}{probable}</span>“{body}”</li>'


def stage_bar(counts: dict[str, int], labels: dict[str, str]) -> str:
    total = sum(counts.values()) or 1
    segs = []
    legend = []
    for stage in STAGE_ORDER:
        n = counts.get(stage, 0)
        if not n:
            continue
        light = " light" if stage in LIGHT_STAGES else ""
        width = n / total * 100
        text = str(n) if width > 3 else ""
        segs.append(f'<span class="{light.strip()}" style="flex:{n};background:{STAGE_COLORS[stage]}" title="{esc(labels.get(stage, stage))}: {n}">{text}</span>')
        legend.append(f'<span><i style="background:{STAGE_COLORS[stage]}"></i>{esc(labels.get(stage, stage))} <b>{n}</b></span>')
    return f'<div class="ch-stagebar">{"".join(segs)}</div><div class="ch-legend">{"".join(legend)}</div>'


def _day(iso: str) -> int:
    return date.fromisoformat(iso[:10]).toordinal()


def company_chart(signals: list[dict], history: list[dict], review: str, labels: dict[str, str], written: list[dict] | None = None) -> str:
    """The company's record on a time line: stage steps above, each counted record as a dot below.
    written: the notes typed on this page (day, author, body). Each is a diamond above the dots, marked
    "written at the firm", whether or not the rules read a step in it."""
    signals = [s for s in signals if s.get("occurred_at") and s.get("received_at") and s["occurred_at"] <= review and s["received_at"] <= review]
    history = sorted((h for h in history if h.get("occurred_at") and h["occurred_at"] <= review), key=lambda h: h["occurred_at"])
    if not signals:
        return ""
    first = min([_day(s["occurred_at"]) for s in signals] + [_day(h["occurred_at"]) for h in history])
    last = _day(review)
    span = max(30, last - first)
    width, height, left, right, step_top, step_h, dot_y = 760, 176, 16, 16, 16, 72, 132
    active = [s for s in STAGE_ORDER if s not in ("Stalled", "Lost")]

    def x(day: int) -> float:
        return round(left + (day - first) / span * (width - left - right), 1)

    def y(stage: str) -> float:
        if stage not in active:
            return step_top + step_h
        return round(step_top + step_h - active.index(stage) / (len(active) - 1) * step_h, 1)

    parts = []
    for year in range(int(signals[0]["occurred_at"][:4]), int(review[:4]) + 1):
        d = _day(f"{year}-01-01")
        if first <= d <= last:
            parts.append(f'<line x1="{x(d)}" x2="{x(d)}" y1="{step_top - 4}" y2="{dot_y + 10}" stroke="#e8ecef"/>')
            parts.append(f'<text x="{x(d) + 4}" y="{dot_y + 28}" fill="#8a94a3" font-size="12">{year}</text>')
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{dot_y}" y2="{dot_y}" stroke="#d8dde3"/>')
    for i, h in enumerate(history):
        x1 = x(_day(h["occurred_at"]))
        x2 = x(_day(history[i + 1]["occurred_at"])) if i + 1 < len(history) else x(last)
        yy = y(h["stage"])
        color = STAGE_COLORS.get(h["stage"], "#6b7482")
        label = labels.get(h["stage"], h["stage"])
        parts.append(f'<line x1="{x1}" x2="{x2}" y1="{yy}" y2="{yy}" stroke="{color}" stroke-width="3.5" stroke-linecap="round"><title>{esc(label)} from {esc(long_date(h["occurred_at"]))}</title></line>')
        if i + 1 < len(history):
            parts.append(f'<line x1="{x2}" x2="{x2}" y1="{yy}" y2="{y(history[i + 1]["stage"])}" stroke="#d8dde3" stroke-dasharray="2 3"/>')
        if i == len(history) - 1 or x2 - x1 > 95:
            parts.append(f'<text x="{min(x1 + 4, width - right - 70)}" y="{yy - 6}" fill="#5f6b7a" font-size="12.5">{esc(label)}</text>')
    for s in signals:
        if s.get("read_by") == "ai":
            fill = "#a6650f"
        elif s.get("counts_for_stage"):
            fill = "#1e4a6e"
        else:
            fill = "#b7c3cf"
        parts.append(f'<circle cx="{x(_day(s["occurred_at"]))}" cy="{dot_y}" r="4.5" fill="{fill}" stroke="#fff" stroke-width="1.5"><title>{esc(long_date(s["occurred_at"]))}: {esc(s.get("summary"))}</title></circle>')
    notes = [n for n in written or [] if n.get("day") and first <= _day(n["day"]) <= last]
    for n in notes:
        cx, cy = x(_day(n["day"])), dot_y - 15
        parts.append(
            f'<path d="M {cx} {cy - 7} L {cx + 6} {cy} L {cx} {cy + 7} L {cx - 6} {cy} Z" fill="#0f6e7a" stroke="#fff" stroke-width="1.5">'
            f'<title>{esc(long_date(n["day"]))}: a note written at the firm by {esc(n.get("author") or "a person not named")}: “{esc(n.get("body"))}”</title></path>'
        )
    parts.append(f'<text x="{width - right}" y="{dot_y + 28}" fill="#8a94a3" font-size="12" text-anchor="end">review {esc(short_date(review))}</text>')
    svg = f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="The company record on a time line">{"".join(parts)}</svg>'
    caption = (
        f"Stage steps above; one dot per record below ({len(signals)} records that had happened and arrived by this date). "
        "Dark dots count toward the stage, light ones are exposure or context, amber ones were read by AI. Hover a dot for the record."
    )
    if notes:
        caption += f" A diamond is a note written at the firm on this page ({len(notes)})."
    return f'<figure class="ch-chart" style="margin:0">{svg}<figcaption>{esc(caption)}</figcaption></figure>'
