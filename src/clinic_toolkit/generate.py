"""Seeded synthetic intake batches that look like transcribed paper records. Every name, date and
phone number is fictional; nothing here comes from a real clinic.

Batch 1 is the first transcription pass. Batch 2 revises some records (a corrected DOB, a new
phone) and adds new ones, as a second pass over the paper files would.
"""
from __future__ import annotations

import csv
import random
from pathlib import Path

FIRST = ["Ama", "Kofi", "Lena", "Marco", "Priya", "Sam", "Tomas", "Yara", "Ines", "Joel", "Nia", "Omar"]
LAST = ["Mensah", "Okafor", "Silva", "Novak", "Haddad", "Reyes", "Lindqvist", "Tanaka", "Byrne", "Osei"]
FIELDS = ["record_id", "first_name", "last_name", "dob", "phone", "visit_date", "reason"]
REASONS = ["checkup", "follow-up", "vaccination", "medication refill", "lab results", "blood pressure"]


def _row(rng: random.Random, i: int) -> dict:
    y, m, d = rng.randint(1945, 2006), rng.randint(1, 12), rng.randint(1, 28)
    return {"record_id": f"GS-{i:04d}", "first_name": rng.choice(FIRST), "last_name": rng.choice(LAST),
            "dob": f"{m:02d}/{d:02d}/{y}", "phone": f"555-{rng.randint(100, 999)}-{rng.randint(1000, 9999)}",
            "visit_date": f"2025-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", "reason": rng.choice(REASONS)}


def _damage(rng: random.Random, row: dict) -> dict:
    """Transcription faults seen on paper records: illegible fields, swapped day/month, bad phones."""
    kind = rng.choice(["blank_dob", "bad_phone", "future_visit", "impossible_dob", "blank_name"])
    row = dict(row)
    if kind == "blank_dob":
        row["dob"] = ""
    elif kind == "bad_phone":
        row["phone"] = row["phone"].replace("-", "")[:7]
    elif kind == "future_visit":
        row["visit_date"] = "2031-02-30"
    elif kind == "impossible_dob":
        row["dob"] = "13/45/1990"
    else:
        row["last_name"] = ""
    return row


def generate(out: Path, seed: int = 7, records: int = 260, fault_rate: float = 0.06) -> dict:
    rng = random.Random(seed)
    base = [_row(rng, i) for i in range(1, records + 1)]
    batch1 = [_damage(rng, r) if rng.random() < fault_rate else r for r in base]
    batch2 = []
    for r in rng.sample(base, 25):  # second pass: corrections and updates for 25 records
        r2 = dict(r)
        if rng.random() < 0.5:
            r2["phone"] = f"555-{rng.randint(100, 999)}-{rng.randint(1000, 9999)}"
        else:
            m, d, y = r2["dob"].split("/")
            r2["dob"] = f"{m}/{d}/{int(y) + 1}"
        batch2.append(r2)
    batch2 += [_row(rng, i) for i in range(records + 1, records + 11)]  # 10 new records
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("batch1.csv", batch1), ("batch2.csv", batch2)):
        with (out / name).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
    return {"batch1": len(batch1), "batch2": len(batch2), "seed": seed}


if __name__ == "__main__":
    import json, sys
    print(json.dumps(generate(Path(sys.argv[1] if len(sys.argv) > 1 else "fixtures"))))
