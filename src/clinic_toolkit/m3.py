"""M3: read-only reviewer handoff packet for one imported batch (see SPEC-M3.md).

    python -m clinic_toolkit.m3 export --db DB --batch CSV --decisions JSON --out PACKET
    python -m clinic_toolkit.m3 demo      # make m3: build the synthetic fixtures and check the golden packet

The packet says, for every field of every row in the batch, whether the current value may be reused
and where it came from. Everything is derived from the M1 schema plus the batch CSV and the reviewer
decisions; the database is opened read-only and the packet is written atomically.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from .importer import FIELDS, connect, import_batch, load_decisions, sha, validate

SCHEMA_VERSION = "clinic-m3-packet/1"
STATUSES = ["new", "changed", "unchanged", "approved", "approval_carried_forward",
            "stale_approval", "open", "rejected", "superseded"]
USABLE = {"new", "changed", "unchanged", "approved", "approval_carried_forward"}
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "m3"


class ExportError(Exception):
    """A clear, user-facing reason the packet could not be produced."""


def _readonly(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise ExportError(f"database not found: {db_path}")
    return sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)


def _decision_view(d: dict | None) -> dict | None:
    if not d:
        return None
    return {"action": d["action"], "reviewer": d["reviewer"], "note": d.get("note", ""), "raw_sha256": d["raw_sha256"]}


def build_packet(db: sqlite3.Connection, batch_csv: Path, decisions: dict) -> dict:
    batch = batch_csv.name
    try:
        text = batch_csv.read_text()
    except OSError as e:
        raise ExportError(f"cannot read batch CSV {batch_csv}: {e.strerror}") from None
    latest = db.execute("SELECT file_sha256 FROM imports WHERE batch=? ORDER BY rowid DESC LIMIT 1", (batch,)).fetchone()
    if latest is None:
        raise ExportError(f"batch {batch} has never been imported into this database")
    if latest[0] != sha(text):
        raise ExportError(f"batch {batch} changed after it was imported (sha256 differs from the last import)")

    entries = []
    for n, row in enumerate(csv.DictReader(text.splitlines()), start=2):
        rid = row["record_id"].strip()
        for field in FIELDS:
            raw = row.get(field, "") or ""
            h = sha(raw)
            decision = decisions.get((rid, field, h))
            exc = db.execute("SELECT reason, status FROM exceptions WHERE record_id=? AND field=? AND batch=? AND raw_sha256=?",
                             (rid, field, batch, h)).fetchone()
            cur = db.execute("SELECT value, batch, row_number, raw, raw_sha256, decided_by FROM field_values WHERE record_id=? AND field=?",
                             (rid, field)).fetchone()
            e = {"record_id": rid, "field": field, "row": n, "raw": raw, "raw_sha256": h,
                 "value": None, "source": None, "prior": None, "reference_value": None,
                 "decision": _decision_view(decision),
                 "exception": {"reason": exc[0], "status": exc[1]} if exc else None}
            source = {"batch": cur[1], "row": cur[2], "raw": cur[3]} if cur else None
            if exc and exc[1] == "rejected":
                status = "rejected"
            elif exc and exc[1] == "open":
                status = "stale_approval" if cur and cur[5] else "open"
                if status == "stale_approval" and not e["decision"]:
                    e["decision"] = _decision_view(decisions.get((rid, field, cur[4])))
                e["reference_value"] = cur[0] if cur else None
                e["source"] = source
            elif cur is None:
                raise ExportError(f"{rid}/{field} row {n} has neither a stored value nor an exception")
            else:
                e["source"] = source
                from_here = (cur[1], cur[2], cur[4]) == (batch, n, h)
                if from_here:
                    hist = db.execute("SELECT value, batch, row_number, raw FROM field_history WHERE record_id=? AND field=? ORDER BY rowid DESC LIMIT 1",
                                      (rid, field)).fetchone()
                    if hist:
                        approved = db.execute("SELECT 1 FROM exceptions WHERE record_id=? AND field=? AND raw_sha256=? AND status='resolved'",
                                              (rid, field, sha(hist[3]))).fetchone() is not None
                        e["prior"] = {"value": hist[0], "batch": hist[1], "row": hist[2], "raw": hist[3], "approved": approved}
                    status = "approved" if cur[5] else ("changed" if hist else "new")
                else:
                    effective = decision["value"] if decision and decision["action"] == "accept" else validate(field, raw)[0]
                    if effective == cur[0]:
                        status = "approval_carried_forward" if cur[5] else "unchanged"
                        if cur[5] and not e["decision"]:
                            e["decision"] = _decision_view(decisions.get((rid, field, cur[4])))
                    else:
                        status = "superseded"
                if status in USABLE:
                    e["value"] = cur[0]
            e["status"], e["usable"] = status, status in USABLE
            entries.append(e)
    entries.sort(key=lambda x: (x["record_id"], x["field"], x["row"]))
    counts = {s: sum(x["status"] == s for x in entries) for s in STATUSES}
    return {"schema_version": SCHEMA_VERSION, "synthetic": True, "batch": batch,
            "source_sha256": latest[0], "counts": counts, "entries": entries}


def render(packet: dict) -> str:
    return json.dumps(packet, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def export_packet(db_path: Path, batch_csv: Path, decisions_path: Path | None, out_path: Path) -> dict:
    """Build the packet and move it into place atomically. On any error nothing is written."""
    try:
        decisions = load_decisions(decisions_path)
    except (OSError, ValueError, KeyError) as e:
        raise ExportError(f"cannot read decisions {decisions_path}: {e}") from None
    with closing(_readonly(Path(db_path))) as db:
        try:
            packet = build_packet(db, Path(batch_csv), decisions)
        except sqlite3.Error as e:
            raise ExportError(f"cannot read database {db_path}: {e}") from None
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out_path.parent, prefix=f".{out_path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(render(packet))
        os.replace(tmp, out_path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return packet


def build_fixture_db(db_path: Path, fixtures: Path = FIXTURES) -> dict:
    """The M3 flow on synthetic fixtures: import A, re-import A with decisions, import B with decisions."""
    db_path.unlink(missing_ok=True)
    decisions = load_decisions(fixtures / "decisions.json")
    with closing(connect(db_path)) as db:
        import_batch(db, fixtures / "batch_a.csv", now="2026-12-11T00:00:01")
        import_batch(db, fixtures / "batch_a.csv", decisions, now="2026-12-11T00:00:02")
        import_batch(db, fixtures / "batch_b.csv", decisions, now="2026-12-11T00:00:03")
    return decisions


def demo(update: bool = False) -> int:
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    db_path, out = reports / "m3.sqlite", reports / "m3_packet_batch_b.json"
    build_fixture_db(db_path)
    packet = export_packet(db_path, FIXTURES / "batch_b.csv", FIXTURES / "decisions.json", out)
    expected = FIXTURES / "expected_packet_batch_b.json"
    if update:
        expected.write_text(out.read_text())
    matches = out.read_bytes() == expected.read_bytes()
    print(json.dumps({"batch": packet["batch"], "counts": packet["counts"],
                      "matches_expected_packet": matches, "packet": str(out.relative_to(ROOT))}, indent=1))
    return 0 if matches else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="clinic_toolkit.m3")
    sub = p.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="write the reviewer handoff packet for one imported batch")
    ex.add_argument("--db", type=Path, required=True)
    ex.add_argument("--batch", type=Path, required=True)
    ex.add_argument("--decisions", type=Path)
    ex.add_argument("--out", type=Path, required=True)
    dm = sub.add_parser("demo", help="build the synthetic fixtures and check the golden packet")
    dm.add_argument("--update-expected", action="store_true")
    args = p.parse_args(argv)
    if args.cmd == "demo":
        return demo(args.update_expected)
    try:
        packet = export_packet(args.db, args.batch, args.decisions, args.out)
    except ExportError as e:
        print(f"m3 export failed: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"batch": packet["batch"], "counts": packet["counts"], "out": str(args.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
