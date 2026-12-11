"""Functional comparison on fictional, independently reproducible intake rows."""
import csv
import json
import sqlite3
from contextlib import closing

import pytest

from clinic_toolkit.generate import FIELDS
from clinic_toolkit.importer import connect, exception_report, import_batch, provenance, sha


def write_batch(path, *changes):
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for change in changes:
            writer.writerow({
                "record_id": "SYN-001", "first_name": "Example", "last_name": "Person",
                "dob": "01/02/1980", "phone": "555-123-4567",
                "visit_date": "2025-01-02", "reason": "fictional checkup",
                **change,
            })
    return path


def snapshot(db):
    values = {}
    for table, order in (("field_values", "record_id,field"),
                         ("field_history", "rowid"), ("exceptions", "record_id,field,batch,raw_sha256"),
                         ("patients", "record_id"), ("imports", "rowid")):
        values[table] = db.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
    return values


def test_partial_import_rolls_back_and_replay_matches_full_rebuild(tmp_path):
    base = write_batch(tmp_path / "original.csv", {"dob": "illegible", "phone": "bad phone"})
    revision = write_batch(tmp_path / "revision.csv",
                           {"dob": "illegible", "phone": "different illegible", "reason": "fictional follow-up"},
                           {"record_id": "SYN-002"})
    decisions = {
        ("SYN-001", field, sha(raw)): {"action": "accept", "value": value, "reviewer": "fixture-reviewer"}
        for field, raw, value in (("dob", "illegible", "1980-01-02"), ("phone", "bad phone", "555-999-0000"))
    }
    with closing(connect(tmp_path / "recovered.sqlite")) as recovered, closing(connect(tmp_path / "full.sqlite")) as full:
        for db in (recovered, full):
            import_batch(db, base, now="t1")
            import_batch(db, base, decisions, now="t2")
        before = snapshot(recovered)
        recovered.executescript("""
            CREATE TRIGGER abort_second_record BEFORE INSERT ON patients
            WHEN NEW.record_id='SYN-002'
            BEGIN SELECT RAISE(ABORT,'synthetic interruption'); END;
        """)
        with pytest.raises(sqlite3.IntegrityError, match="synthetic interruption"):
            import_batch(recovered, revision, decisions, now="t3")
        assert snapshot(recovered) == before
        recovered.execute("DROP TRIGGER abort_second_record")

        import_batch(full, revision, decisions, now="t3")
        summary = import_batch(recovered, revision, decisions, now="t3")
        assert snapshot(recovered) == snapshot(full)

        current = provenance(recovered, "SYN-001")
        assert current["dob"]["decided_by"] == "fixture-reviewer"
        assert current["dob"]["value"] == "1980-01-02"
        assert current["phone"]["raw"] == "bad phone"
        assert current["reason"]["value"] == "fictional follow-up"
        assert current["reason"]["batch"] == "revision.csv"
        conflicts = [row for row in exception_report(recovered) if row["status"] == "open"]
        assert [(row["record_id"], row["field"], row["raw"]) for row in conflicts] == [
            ("SYN-001", "phone", "different illegible")
        ]
        replay = import_batch(recovered, revision, decisions, now="t4")
        assert replay["stored"] == replay["replaced"] == replay["exceptions"] == 0
        print(json.dumps({
            "synthetic": True, "rollback_preserved_prior_state": True,
            "replay_matches_full_rebuild": True, "summary": summary,
            "unchanged_approval": "SYN-001/dob",
            "changed_value": "SYN-001/reason",
            "returned_to_review": "SYN-001/phone",
        }, sort_keys=True))
