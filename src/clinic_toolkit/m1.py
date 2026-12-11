"""M1 demo on synthetic batches -> reports/m1.json and reports/exceptions.csv.

1. Import batch 1; failed fields go to the exception report.
2. A (synthetic) reviewer decides three exceptions: accept a corrected value for two, reject one.
3. Re-import batch 1 with the decisions: they apply, and a second identical re-import changes nothing.
4. Import batch 2 (revised and new records): changed fields keep their history.
"""
import csv
import json
from pathlib import Path

from .generate import generate
from .importer import connect, exception_report, import_batch, provenance

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    fx = ROOT / "fixtures"
    gen = generate(fx)
    db_path = ROOT / "reports" / "m1.sqlite"
    db_path.parent.mkdir(exist_ok=True)
    db_path.unlink(missing_ok=True)
    db = connect(db_path)
    first = import_batch(db, fx / "batch1.csv", now="2026-12-11T00:00:01")
    open_ex = [e for e in exception_report(db) if e["status"] == "open"]
    picks = open_ex[:3]
    decisions = [
        {"record_id": picks[0]["record_id"], "field": picks[0]["field"], "raw_sha256": picks[0]["raw_sha256"],
         "action": "accept", "value": "corrected-by-reviewer", "reviewer": "reviewer-A", "note": "read from paper file"},
        {"record_id": picks[1]["record_id"], "field": picks[1]["field"], "raw_sha256": picks[1]["raw_sha256"],
         "action": "accept", "value": "corrected-by-reviewer", "reviewer": "reviewer-A", "note": "read from paper file"},
        {"record_id": picks[2]["record_id"], "field": picks[2]["field"], "raw_sha256": picks[2]["raw_sha256"],
         "action": "reject", "reviewer": "reviewer-B", "note": "illegible on paper; leave empty"},
    ]
    (ROOT / "reports" / "decisions.json").write_text(json.dumps(decisions, indent=1))
    by_key = {(d["record_id"], d["field"], d["raw_sha256"]): d for d in decisions}
    with_decisions = import_batch(db, fx / "batch1.csv", by_key, now="2026-12-11T00:00:02")
    replay = import_batch(db, fx / "batch1.csv", by_key, now="2026-12-11T00:00:03")
    second = import_batch(db, fx / "batch2.csv", by_key, now="2026-12-11T00:00:04")
    report = exception_report(db)
    with (ROOT / "reports" / "exceptions.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(report[0]))
        w.writeheader()
        w.writerows(report)
    history = db.execute("SELECT count(*), count(DISTINCT record_id) FROM field_history").fetchone()
    out = {
        "synthetic": gen, "patients": db.execute("SELECT count(*) FROM patients").fetchone()[0],
        "batch1": first, "batch1_with_decisions": with_decisions, "batch1_replay": replay, "batch2": second,
        "exceptions": {s: sum(e["status"] == s for e in report) for s in ("open", "resolved", "rejected")},
        "field_history": {"rows": history[0], "records": history[1]},
        "example_provenance": provenance(db, picks[0]["record_id"]),
        "checks": {
            "replay_changes_nothing": replay["stored"] == replay["replaced"] == replay["exceptions"] == 0,
            "decisions_applied": with_decisions["decisions_applied"] == 3,
            "decided_values_carry_reviewer": provenance(db, picks[0]["record_id"])[picks[0]["field"]]["decided_by"] == "reviewer-A",
            "revisions_keep_history": second["replaced"] > 0 and history[0] == second["replaced"],
            "rejection_recorded": sum(e["status"] == "rejected" for e in report) == 1,
        },
    }
    out["passed"] = all(out["checks"].values())
    (ROOT / "reports" / "m1.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("patients", "batch1", "batch1_with_decisions", "batch1_replay", "batch2", "exceptions", "field_history", "checks", "passed")}, indent=1))
    raise SystemExit(0 if out["passed"] else 1)


if __name__ == "__main__":
    main()
