"""Run the Calder Hollis pipeline. Steps 5 to 10 repeat for each review date."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from calder_abm import (
    attribution,
    clean,
    evaluate,
    failures,
    identity,
    ingest,
    marketing_measures,
    measurement,
    notes,
    prioritize,
    priority,
    recommend,
    signals,
    stages,
    summary,
    tone,
    uncertainty,
)
from calder_abm.config_loader import load_all
from calder_abm.db import init_db, insert_many
from calder_abm.paths import data_root
from calder_abm.util import dumps


def run_pipeline(
    messy: bool = True,
    clean_twin: bool = True,
    do_evaluate: bool = True,
    write_partner: bool = True,
    write_docs: bool = True,
    yes: bool = False,
    ask=input,
) -> None:
    """Build the books. In live mode the run prints a cost estimate and waits for yes before the first model call;
    yes=True (the --yes flag) skips the question. Anything else stops before any call and the AI steps run as saved mode."""
    root = data_root()
    raw = root / "raw" / "target_accounts.csv"
    if not raw.exists():
        from calder_abm.generate_data import generate

        generate()
    cfg = load_all()
    reviews = cfg["scenario"]["review_dates"]
    spend = {"asked": False, "yes": yes, "ask": ask, "builds": int(bool(messy)) + int(bool(clean_twin))}
    messy_db = None
    if messy:
        messy_db = root / "calder_abm.db"
        _build(root / "raw", messy_db, "messy", reviews, cfg, spend)
    if clean_twin:
        _build(root / "clean", root / "calder_abm_clean.db", "clean", reviews, cfg, spend)
    if do_evaluate and messy_db is not None:
        from calder_abm.db import connect

        conn = connect(messy_db)
        result = evaluate.run(conn)
        conn.commit()
        conn.close()
        if result.get("skipped"):
            print("No answer key. Evaluation skipped.")
        else:
            print(f"Evaluation: {result['matched']} of {result['total']} checks matched.")
    if write_docs and messy_db is not None:
        from calder_abm.db import connect

        conn = connect(messy_db)
        failures.write_doc(conn, reviews[-1])
        conn.close()
    if write_partner and messy_db is not None:
        from calder_abm.partner_view import write_partner_view

        write_partner_view(messy_db)
    _digest(messy_db, reviews[-1] if reviews else None)


def _build(source, db_path, variant: str, reviews: list[str], cfg: dict, spend: dict | None = None, extra_issues: list[dict] | None = None) -> None:
    """extra_issues: data problems found before the files were read (the one account list logs renamed ids here)."""
    print(f"Building {variant} database from {source}")
    conn = init_db(db_path)
    insert_many(
        conn,
        "programs",
        [
            {"program_id": row["id"], "program_name": row["name"], "spend": int(row["spend"])}
            for row in cfg["scenario"]["programs"]
        ],
    )
    conn.execute(
        "INSERT INTO pipeline_runs (variant, started_at, review_dates) VALUES (?, ?, ?)",
        (variant, datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"), dumps(reviews)),
    )
    ingest.run(conn, source)
    clean.run(conn)
    if extra_issues:
        insert_many(conn, "data_quality_issues", extra_issues)
    identity.run(conn)
    signals.run(conn)
    notes.run(conn)
    from calder_abm.ai_mode import mode as ai_mode

    if ai_mode() == "live" and spend is not None and not spend["asked"]:
        from calder_abm import ai_spend

        spend["asked"] = True
        if not ai_spend.confirm(conn, cfg, builds=spend["builds"], skip=spend["yes"], ask=spend["ask"]):
            ai_spend.stop()
    if ai_mode() != "off":
        from calder_abm.ai_reader import run as read_ai_notes

        read_ai_notes(conn)
    tone.read(conn)
    for review in reviews:
        stages.run(conn, review)
        uncertainty.run(conn, review)
        recommend.run(conn, review)
        prioritize.run(conn, review)
        measurement.run(conn, review)
        marketing_measures.run(conn, review)
        priority.run(conn, review)
        attribution.run(conn, review)
        summary.run(conn, review)
        failures.run(conn, review)
        tone.run(conn, review)  # last: a reading only, no rule above reads it
        if ai_mode() != "off":
            from calder_abm.ai_adviser import run as draft_next_steps

            draft_next_steps(conn, review)
    conn.commit()
    conn.close()


def _digest(db_path, review: str | None) -> None:
    if db_path is None or review is None or not db_path.exists():
        return
    from calder_abm.db import connect

    conn = connect(db_path)
    print(f"Month-24 snapshot ({review})")
    rows = conn.execute(
        """
        SELECT a.account_name, s.stage, s.trend, s.confidence, s.attention, r.action_id
        FROM account_assessments s
        JOIN accounts a ON a.account_id = s.account_id
        LEFT JOIN recommendations r ON r.account_id = s.account_id AND r.review_date = s.review_date
        WHERE s.review_date = ?
          AND a.account_name IN (
            'ABC Corp', 'Ivenbrook Energy', 'Alcott Insurance', 'Pellam Industries',
            'Hart & Voss Logistics', 'Sable Harbor Bank', 'Quarry Health System',
            'Redcedar Municipal', 'Brightspan Utilities', 'Marrow Street Holdings',
            'Oldwick Mutual', 'Lantern & Coe', 'Fenwick Goods', 'Greycote Mutual',
            'Vesper Analytics', 'Ostler Packaging', 'Nimblepath Software'
          )
        ORDER BY a.account_name
        """,
        (review,),
    ).fetchall()
    for row in rows:
        print(f"  {row['account_name']}: {row['stage']} | {row['trend']} | {row['confidence']} | {row['attention']} | {row['action_id']}")
    print("Marketing verdicts:")
    for row in conn.execute(
        """
        SELECT p.program_name, b.evidence_level, b.verdict
        FROM budget_recommendations b
        JOIN programs p ON p.program_id = b.program_id
        WHERE b.review_date = ?
        ORDER BY p.program_name
        """,
        (review,),
    ):
        print(f"  {row['program_name']}: {row['evidence_level']} → {row['verdict']}")
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Calder Hollis databases.")
    parser.add_argument("--messy", action="store_true", help="Messy data only: no clean twin and no evaluation.")
    parser.add_argument("--yes", action="store_true", help="Live mode: print the cost estimate and start without asking.")
    args = parser.parse_args()
    if args.messy:
        run_pipeline(messy=True, clean_twin=False, do_evaluate=False, yes=args.yes)
    else:
        run_pipeline(yes=args.yes)


if __name__ == "__main__":
    main()
