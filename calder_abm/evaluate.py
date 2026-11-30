"""Compare the pipeline with the hidden answer key. This is the only step that reads it."""

from __future__ import annotations

import csv

from pathlib import Path

from calder_abm.db import insert_many
from calder_abm.paths import data_root


def run(conn) -> dict:
    key_dir = data_root() / "answer_key"
    expected_path = key_dir / "expected_assessments.csv"
    notes_path = key_dir / "notes_truth.csv"
    if not expected_path.exists():
        return {"skipped": True}
    accounts = {row["account_name"]: row["account_id"] for row in conn.execute("SELECT account_id, account_name FROM accounts")}
    results = []
    matched = 0
    total = 0
    with expected_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            account_id = accounts.get(row["account_name"])
            review = row["review_date"]
            if not account_id:
                results.append(_row(review, row["account_name"], row.get("stage", ""), "", 0, "Company not in the database."))
                total += 1
                continue
            assessment = conn.execute(
                "SELECT * FROM account_assessments WHERE account_id = ? AND review_date = ?",
                (account_id, review),
            ).fetchone()
            action = conn.execute(
                "SELECT action_id FROM recommendations WHERE account_id = ? AND review_date = ?",
                (account_id, review),
            ).fetchone()
            checks = {
                "stage": assessment["stage"] if assessment else "",
                "trend": assessment["trend"] if assessment else "",
                "confidence": assessment["confidence"] if assessment else "",
                "attention": assessment["attention"] if assessment else "",
                "action_id": action["action_id"] if action else "",
            }
            for field, actual in checks.items():
                expected = (row.get(field) or "").strip()
                if not expected:
                    continue
                ok = actual == expected
                total += 1
                matched += int(ok)
                results.append(_row(review, f"{row['account_name']}:{field}", expected, actual, int(ok), ""))
    if notes_path.exists():
        findings = {
            (row["note_id"], row["category"]): row
            for row in conn.execute("SELECT note_id, category, signal_type FROM notes_findings")
        }
        known = hedge = para = 0
        known_hit = hedge_ok = para_miss = para_read = 0
        with notes_path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                category = row["category"]
                note_id = row["note_id"]
                if category == "known":
                    known += 1
                    hit = any(key[0] == note_id and key[1] == "matched" for key in findings)
                    known_hit += int(hit)
                elif category == "hedge":
                    hedge += 1
                    hedged = any(key[0] == note_id and key[1] == "hedged" for key in findings)
                    leaked = any(key[0] == note_id and key[1] == "matched" for key in findings)
                    hedge_ok += int(hedged and not leaked)
                elif category == "paraphrase":
                    para += 1
                    leaked = any(key[0] == note_id and key[1] == "matched" for key in findings)
                    para_miss += int(not leaked)
                    para_read += int(any(key[0] == note_id and key[1] == "ai_matched" for key in findings))
        from calder_abm.ai_mode import mode as ai_mode

        if ai_mode() == "off":
            paraphrase_line = f"{para_miss} of {para} paraphrases missed on purpose"
        else:
            paraphrase_line = f"{para_read} of {para} paraphrases read by AI"
        results.append(_row("", "notes:known", str(known), str(known_hit), int(known == known_hit or known_hit >= known), f"{known_hit} of {known} known phrases caught"))
        results.append(_row("", "notes:hedge", str(hedge), str(hedge_ok), int(hedge_ok == hedge), f"{hedge_ok} of {hedge} hedges held back"))
        results.append(_row("", "notes:paraphrase", str(para), str(para_read if ai_mode() != "off" else para_miss), 1, paraphrase_line))
    insert_many(conn, "evaluation_results", results)
    return {"skipped": False, "matched": matched, "total": total}


def _notes_truth() -> dict[str, dict]:
    path = data_root() / "answer_key" / "notes_truth.csv"
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["note_id"]: row for row in csv.DictReader(handle)}


def main(argv: list[str] | None = None) -> int:
    import argparse

    from calder_abm.ai_reader import evaluate_notes_file

    parser = argparse.ArgumentParser(description="Check the pipeline, or score the AI notes reader.")
    parser.add_argument("--ai-notes", help="CSV of reworded notes. The same columns as data/raw/notes.csv.")
    parser.add_argument("--model", help="provider:model. Defaults to reader_model in the config.")
    parser.add_argument("--compare", choices=["candidates", "step_up"], help="Score every model in that list. Live mode only.")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--from-runs", nargs="*", help="Rebuild the report and scoreboard from saved run files. No network.")
    parser.add_argument("--flagged-review", help="A flagged_review csv with right/wrong marks, for rule 2.")
    parser.add_argument("--only", nargs="*", help="Rerun only these models; the others' latest complete runs are reused.")
    parser.add_argument("--yes", action="store_true", help="Start without asking after the cost estimate.")
    args = parser.parse_args(argv)
    if not args.ai_notes:
        print("The pipeline calls evaluate.run. To score the AI notes reader, pass --ai-notes.")
        return 0
    print(
        evaluate_notes_file(
            Path(args.ai_notes),
            _notes_truth(),
            model_id=args.model,
            compare=args.compare,
            runs=args.runs,
            from_runs=[Path(p) for p in (args.from_runs or [])] or None,
            flagged_review=Path(args.flagged_review) if args.flagged_review else None,
            only=args.only or None,
            confirm=not args.yes,
        )
    )
    return 0


def _row(review, key, expected, actual, matched, detail) -> dict:
    return {
        "review_date": review or None,
        "item_key": key,
        "expected": expected,
        "actual": actual,
        "matched": matched,
        "detail": detail,
    }


if __name__ == "__main__":
    raise SystemExit(main())
