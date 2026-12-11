import csv
from pathlib import Path

from clinic_toolkit.importer import connect, exception_report, import_batch, provenance, sha, validate

FIELDS = ["record_id", "first_name", "last_name", "dob", "phone", "visit_date", "reason"]


def write(path: Path, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return path


def row(**kw):
    base = {"record_id": "GS-0001", "first_name": "Ama", "last_name": "Mensah", "dob": "02/03/1990",
            "phone": "555-123-4567", "visit_date": "2025-03-01", "reason": "checkup"}
    return {**base, **kw}


def test_validation_rules():
    assert validate("dob", "02/03/1990") == ("1990-02-03", None)
    assert validate("dob", "13/45/1990")[1] == "not a valid MM/DD/YYYY date"
    assert validate("phone", "5551234")[1].startswith("phone")
    assert validate("visit_date", "2031-02-20")[1] == "visit in the future"
    assert validate("last_name", " ")[1] == "blank"


def test_provenance_exceptions_and_idempotent_replay(tmp_path):
    db = connect(tmp_path / "t.sqlite")
    f = write(tmp_path / "b1.csv", [row(), row(record_id="GS-0002", phone="5551234")])
    first = import_batch(db, f)
    assert first["exceptions"] == 1 and first["stored"] == 11
    p = provenance(db, "GS-0001")["dob"]
    assert (p["value"], p["batch"], p["row"], p["raw"]) == ("1990-02-03", "b1.csv", 2, "02/03/1990")
    again = import_batch(db, f)
    assert again["stored"] == again["replaced"] == again["exceptions"] == 0


def test_decision_applies_only_to_the_raw_value_it_was_made_against(tmp_path):
    db = connect(tmp_path / "t.sqlite")
    f1 = write(tmp_path / "b1.csv", [row(phone="5551234")])
    import_batch(db, f1)
    d = {("GS-0001", "phone", sha("5551234")): {"action": "accept", "value": "555-123-4000", "reviewer": "r1"}}
    assert import_batch(db, f1, d)["decisions_applied"] == 1
    assert provenance(db, "GS-0001")["phone"]["decided_by"] == "r1"
    assert [e["status"] for e in exception_report(db)] == ["resolved"]
    f2 = write(tmp_path / "b2.csv", [row(phone="555-12")])  # the source was revised
    s = import_batch(db, f2, d)
    assert s["decisions_applied"] == 0 and s["exceptions"] == 1, "a revised raw value goes back to review"


def test_revision_keeps_history(tmp_path):
    db = connect(tmp_path / "t.sqlite")
    import_batch(db, write(tmp_path / "b1.csv", [row()]))
    s = import_batch(db, write(tmp_path / "b2.csv", [row(phone="555-999-0000")]))
    assert s["replaced"] == 1
    assert db.execute("SELECT value, batch FROM field_history").fetchall() == [("555-123-4567", "b1.csv")]
