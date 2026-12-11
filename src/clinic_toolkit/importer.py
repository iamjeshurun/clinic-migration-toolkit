"""Replayable import into SQLite with field-level provenance, validation exceptions and reviewer
decisions.

- Every stored field value keeps its provenance: batch, row number, column and raw value.
- A row field that fails validation is not stored; it goes to `exceptions` with a reason.
- Reviewer decisions (accept a corrected value, or reject a field) are keyed by record, field and
  the sha256 of the raw value they were made against. A decision applies only while that raw value
  is still the one being imported, so a revised source value goes back to review instead of being
  silently overridden.
- Importing the same batch again changes nothing (idempotent).
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

FIELDS = ["first_name", "last_name", "dob", "phone", "visit_date", "reason"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS patients(record_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS field_values(
  record_id TEXT, field TEXT, value TEXT, batch TEXT, row_number INTEGER, raw TEXT, raw_sha256 TEXT,
  decided_by TEXT, imported_at TEXT, PRIMARY KEY(record_id, field));
CREATE TABLE IF NOT EXISTS field_history(
  record_id TEXT, field TEXT, value TEXT, batch TEXT, row_number INTEGER, raw TEXT, replaced_at TEXT);
CREATE TABLE IF NOT EXISTS exceptions(
  record_id TEXT, field TEXT, batch TEXT, row_number INTEGER, raw TEXT, raw_sha256 TEXT, reason TEXT,
  status TEXT DEFAULT 'open', UNIQUE(record_id, field, batch, raw_sha256));
CREATE TABLE IF NOT EXISTS imports(batch TEXT, file_sha256 TEXT, imported_at TEXT, summary TEXT);
"""
PHONE = re.compile(r"^555-\d{3}-\d{4}$")


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def validate(field: str, raw: str) -> tuple[str | None, str | None]:
    """Return (normalized value, None) or (None, reason)."""
    raw = raw.strip()
    if field in ("first_name", "last_name", "reason"):
        return (raw, None) if raw else (None, "blank")
    if field == "phone":
        return (raw, None) if PHONE.match(raw) else (None, "phone not in 555-NNN-NNNN form")
    if field == "dob":
        if not raw:
            return None, "blank"
        try:
            d = datetime.strptime(raw, "%m/%d/%Y").date()
        except ValueError:
            return None, "not a valid MM/DD/YYYY date"
        return (d.isoformat(), None) if date(1900, 1, 1) <= d <= date(2026, 12, 31) else (None, "implausible birth date")
    if field == "visit_date":
        try:
            d = date.fromisoformat(raw)
        except ValueError:
            return None, "not a valid ISO date"
        return (d.isoformat(), None) if d <= date(2026, 12, 31) else (None, "visit in the future")
    raise ValueError(field)


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def load_decisions(path: Path | None) -> dict:
    """decisions.json: [{record_id, field, raw_sha256, action: accept|reject, value?, reviewer, note}]"""
    if not path or not path.exists():
        return {}
    return {(d["record_id"], d["field"], d["raw_sha256"]): d for d in json.loads(path.read_text())}


def import_batch(db: sqlite3.Connection, csv_path: Path, decisions: dict | None = None, now: str | None = None) -> dict:
    decisions = decisions or {}
    now = now or datetime.now().isoformat(timespec="seconds")
    batch = csv_path.name
    summary = {"rows": 0, "stored": 0, "unchanged": 0, "replaced": 0, "exceptions": 0, "decisions_applied": 0}
    with db:
        for n, row in enumerate(csv.DictReader(csv_path.open()), start=2):
            summary["rows"] += 1
            rid = row["record_id"].strip()
            db.execute("INSERT OR IGNORE INTO patients VALUES (?)", (rid,))
            for field in FIELDS:
                raw = row.get(field, "") or ""
                h = sha(raw)
                decision = decisions.get((rid, field, h))
                value, reason, by = None, None, None
                if decision and decision["action"] == "accept":
                    value, by = decision["value"], decision["reviewer"]
                elif decision and decision["action"] == "reject":
                    reason, by = f"rejected by {decision['reviewer']}: {decision.get('note', '')}", decision["reviewer"]
                else:
                    value, reason = validate(field, raw)
                summary["decisions_applied"] += decision is not None
                if value is None:
                    cur = db.execute("INSERT OR IGNORE INTO exceptions(record_id, field, batch, row_number, raw, raw_sha256, reason, status) VALUES (?,?,?,?,?,?,?,?)",
                                     (rid, field, batch, n, raw, h, reason, "rejected" if by else "open"))
                    summary["exceptions"] += cur.rowcount
                    if by:  # a reviewer rejected this exact raw value
                        db.execute("UPDATE exceptions SET status='rejected', reason=? WHERE record_id=? AND field=? AND raw_sha256=?",
                                   (reason, rid, field, h))
                    continue
                old = db.execute("SELECT value, batch, row_number, raw FROM field_values WHERE record_id=? AND field=?", (rid, field)).fetchone()
                if old and old[0] == value:
                    summary["unchanged"] += 1
                    continue
                if old:
                    db.execute("INSERT INTO field_history VALUES (?,?,?,?,?,?,?)", (rid, field, *old, now))
                    summary["replaced"] += 1
                else:
                    summary["stored"] += 1
                db.execute("INSERT OR REPLACE INTO field_values VALUES (?,?,?,?,?,?,?,?,?)",
                           (rid, field, value, batch, n, raw, h, by, now))
                if by:
                    db.execute("UPDATE exceptions SET status='resolved' WHERE record_id=? AND field=? AND raw_sha256=?", (rid, field, h))
        db.execute("INSERT INTO imports VALUES (?,?,?,?)", (batch, sha(csv_path.read_text()), now, json.dumps(summary)))
    return summary


def exception_report(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute("SELECT record_id, field, batch, row_number, raw, raw_sha256, reason, status FROM exceptions ORDER BY record_id, field").fetchall()
    return [dict(zip(["record_id", "field", "batch", "row", "raw", "raw_sha256", "reason", "status"], r)) for r in rows]


def provenance(db: sqlite3.Connection, record_id: str) -> dict:
    cur = db.execute("SELECT field, value, batch, row_number, raw, decided_by FROM field_values WHERE record_id=? ORDER BY field", (record_id,))
    return {f: {"value": v, "batch": b, "row": r, "raw": raw, "decided_by": d} for f, v, b, r, raw, d in cur}
