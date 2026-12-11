# Clinic migration toolkit

Paper-record transcriptions can contain invalid fields, and a later batch can correct a value that a reviewer has already examined. This Python and SQLite toolkit imports synthetic batches, retains field-level provenance, and makes interrupted imports safe to replay.

**Attribution.** The 250+ paper records migrated to SQLite, with 99% audited field accuracy, are results of the original Good Samaritan Clinic internship. That work and its data are not in this repository. This toolkit is an independent public re-creation; every number it reports comes from its own synthetic fixtures.

## Design decision

Every stored field points to its source batch, row, and raw value. A review decision is scoped to the record, field, and SHA-256 of the exact raw value reviewed. A revised raw value can go back to review while the old approved value retains its provenance. The importer applies each batch in a transaction.

The rejected alternative is to overwrite the current record on each import and keep one lasting reviewer override per field. That approach loses the previous source and can silently apply an old decision to changed input.

## Verified results

- The first synthetic batch contained **260 rows**. The importer stored **1,537 field values** and raised **23 exceptions**.
- Identical replay stored or replaced zero values and raised zero new exceptions. The revision batch replaced **23 fields**, each with a history row.
- The interrupted-import fixture rolled back, and replay matched a clean rebuild from the same source and review history. An unchanged approval survived and an invalid revision returned to review.
- The reviewer handoff packet for synthetic batch B listed **12 entries** and matched the expected fixture byte for byte. Replaying the batch gave an identical packet, and exporting left the database SHA-256 unchanged. [Status and CI evidence](STATUS.md)

## Run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install pytest
make test m1 m2 m3
```

| Target | What it does |
|---|---|
| `make test` | Runs the functional tests |
| `make m1` | Generates synthetic batches and writes the comparison and exception reports under `reports/` |
| `make m2` | Injects an import failure, verifies rollback, and compares replay with a clean rebuild |
| `make m3` | Exports a read-only reviewer handoff packet for a synthetic batch and checks it against the expected fixture |

## Scope and remaining work

The repository demonstrates synthetic records only. It has not been validated on production clinical data. A production integration and an interchange export would require an agreed downstream workflow and validation.
