"""M3 functional tests: reviewer handoff packet on synthetic fixtures (SPEC-M3.md acceptance criteria)."""
import csv
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing

import pytest

from clinic_toolkit.generate import FIELDS
from clinic_toolkit.importer import connect, import_batch, load_decisions
from clinic_toolkit.m3 import FIXTURES, STATUSES, USABLE, build_fixture_db, export_packet, main


@pytest.fixture
def env(tmp_path):
    fx = tmp_path / "fx"
    shutil.copytree(FIXTURES, fx)
    db = tmp_path / "m3.sqlite"
    build_fixture_db(db, fx)
    return {"fx": fx, "db": db, "decisions": load_decisions(fx / "decisions.json"), "tmp": tmp_path}


def export(env, batch="batch_b.csv", name="packet.json"):
    out = env["tmp"] / "out" / name
    export_packet(env["db"], env["fx"] / batch, env["fx"] / "decisions.json", out)
    return out


def by_key(packet):
    return {(e["record_id"], e["field"]): e for e in packet["entries"]}


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_golden_packet_matches_and_counts_are_consistent(env):
    out = export(env)
    assert out.read_bytes() == (FIXTURES / "expected_packet_batch_b.json").read_bytes()
    packet = json.loads(out.read_text())
    assert packet["schema_version"] == "clinic-m3-packet/1" and packet["batch"] == "batch_b.csv"
    assert set(packet["counts"]) == set(STATUSES)
    for s in STATUSES:
        assert packet["counts"][s] == sum(e["status"] == s for e in packet["entries"])
    assert {e["status"] for e in packet["entries"]} == set(STATUSES) - {"superseded"}
    keys = [(e["record_id"], e["field"], e["row"]) for e in packet["entries"]]
    assert keys == sorted(keys) and len(keys) == 2 * 6
    for e in packet["entries"]:
        assert e["usable"] == (e["status"] in USABLE)
        assert (e["value"] is not None) == e["usable"]


def test_lineage_of_changed_carried_and_stale_fields(env):
    e = by_key(json.loads(export(env).read_text()))
    changed = e["SYN-101", "reason"]
    assert changed["status"] == "changed"
    assert changed["source"] == {"batch": "batch_b.csv", "row": 2, "raw": "fictional follow-up"}
    assert changed["prior"] == {"batch": "batch_a.csv", "row": 2, "raw": "fictional checkup",
                                "value": "fictional checkup", "approved": False}

    carried = e["SYN-101", "phone"]
    assert carried["status"] == "approval_carried_forward" and carried["value"] == "555-010-0100"
    assert carried["source"]["batch"] == "batch_a.csv"
    assert carried["decision"]["reviewer"] == "reviewer-A" and carried["decision"]["action"] == "accept"

    stale = e["SYN-101", "dob"]
    assert stale["status"] == "stale_approval" and stale["usable"] is False and stale["value"] is None
    assert stale["reference_value"] == "1980-01-02" and stale["decision"]["reviewer"] == "reviewer-A"
    assert stale["exception"]["status"] == "open" and stale["raw"] == "02/30/1980"

    assert e["SYN-101", "visit_date"]["status"] == "open"
    assert e["SYN-101", "visit_date"]["reference_value"] == "2025-03-01"
    assert e["SYN-101", "last_name"]["status"] == "rejected"
    assert e["SYN-101", "last_name"]["decision"]["reviewer"] == "reviewer-B"
    assert e["SYN-101", "first_name"]["status"] == "unchanged"
    approved = e["SYN-102", "phone"]
    assert approved["status"] == "approved" and approved["value"] == "555-010-0102"
    assert approved["source"] == {"batch": "batch_b.csv", "row": 3, "raw": "555-0102"}


def test_identical_replay_gives_byte_identical_packet(env):
    before = export(env, name="before.json").read_bytes()
    with closing(connect(env["db"])) as db:
        s = import_batch(db, env["fx"] / "batch_b.csv", env["decisions"], now="2026-12-12T00:00:00")
    assert s["stored"] == s["replaced"] == s["exceptions"] == 0
    assert export(env, name="after.json").read_bytes() == before


def test_failed_import_keeps_last_packet_and_unimported_batch_errors(env, capsys):
    before = export(env, name="before.json").read_bytes()
    batch_c = env["fx"] / "batch_c.csv"
    with batch_c.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        base = {"first_name": "Example", "last_name": "Person", "dob": "01/02/1980", "phone": "555-123-4567",
                "visit_date": "2025-05-05", "reason": "fictional recheck"}
        w.writerow({"record_id": "SYN-101", **base})
        w.writerow({"record_id": "SYN-103", **base})
    with closing(connect(env["db"])) as db:
        db.executescript("""CREATE TRIGGER abort_c BEFORE INSERT ON patients WHEN NEW.record_id='SYN-103'
                            BEGIN SELECT RAISE(ABORT,'synthetic interruption'); END;""")
        with pytest.raises(sqlite3.IntegrityError, match="synthetic interruption"):
            import_batch(db, batch_c, env["decisions"], now="2026-12-12T00:00:00")
        db.execute("DROP TRIGGER abort_c")
        db.commit()
    assert export(env, name="after.json").read_bytes() == before
    out = env["tmp"] / "out" / "c.json"
    rc = main(["export", "--db", str(env["db"]), "--batch", str(batch_c),
               "--decisions", str(env["fx"] / "decisions.json"), "--out", str(out)])
    assert rc == 2 and not out.exists()
    assert "never been imported" in capsys.readouterr().err


def test_export_does_not_change_the_database(env):
    before = file_sha(env["db"])
    export(env)
    export(env, batch="batch_a.csv", name="a.json")
    assert file_sha(env["db"]) == before


def test_earlier_batch_reports_superseded_fields(env):
    e = by_key(json.loads(export(env, batch="batch_a.csv", name="a.json").read_text()))
    reason = e["SYN-101", "reason"]
    assert reason["status"] == "superseded" and reason["usable"] is False and reason["value"] is None
    assert reason["source"] == {"batch": "batch_b.csv", "row": 2, "raw": "fictional follow-up"}
    assert e["SYN-101", "phone"]["status"] == "approved"
    assert e["SYN-101", "first_name"]["status"] == "new"


def test_empty_batch_gives_empty_packet(env):
    with closing(connect(env["db"])) as db:
        import_batch(db, env["fx"] / "batch_empty.csv", now="2026-12-12T00:00:00")
    packet = json.loads(export(env, batch="batch_empty.csv", name="empty.json").read_text())
    assert packet["entries"] == [] and set(packet["counts"].values()) == {0}


@pytest.mark.parametrize("case", ["unknown", "edited"])
def test_errors_exit_2_and_leave_existing_output_untouched(env, capsys, case):
    out = env["tmp"] / "existing.json"
    out.write_text("previous packet\n")
    if case == "unknown":
        batch = env["fx"] / "batch_unknown.csv"
        shutil.copy(env["fx"] / "batch_empty.csv", batch)
        expect = "never been imported"
    else:
        batch = env["fx"] / "batch_b.csv"
        batch.write_text(batch.read_text().replace("fictional follow-up", "edited after import"))
        expect = "changed after it was imported"
    rc = main(["export", "--db", str(env["db"]), "--batch", str(batch),
               "--decisions", str(env["fx"] / "decisions.json"), "--out", str(out)])
    assert rc == 2
    assert expect in capsys.readouterr().err
    assert out.read_text() == "previous packet\n"
    assert [p.name for p in out.parent.iterdir() if p.name.startswith(".existing")] == []
