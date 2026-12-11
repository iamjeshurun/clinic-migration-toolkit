# Clinic migration toolkit · M3 spec: reviewer handoff packet

Status: approved scope, tightened for implementation. M1 and M2 already cover provenance, reviewer decisions, and replay after a failed import. M3 adds a read-only handoff for a second reviewer who needs to know, for one imported batch, which fields are safe to reuse and which still need review.

All data is synthetic. FHIR, network delivery, real clinic data and production integration are out of scope. A FHIR milestone would need a named downstream consumer and a resource/profile contract first.

## Inputs

`export_packet(db_path, batch_csv, decisions_path, out_path)` and the CLI
`python -m clinic_toolkit.m3 export --db DB --batch CSV --decisions JSON --out PACKET`.

- **Database:** an M1/M2 SQLite file. The schema is unchanged. The export opens it with `mode=ro`, so it cannot write, and does not call `connect()` (which would run `CREATE TABLE`).
- **Batch CSV:** the source file that was imported. It is needed because M1 records nothing for a field whose value did not change, so the database alone cannot show which fields a batch carried forward. The batch identity is the file name, as in M1.
- **Decisions:** the reviewer decisions file used for imports (`decisions.json`, same format as M1). It supplies the reviewer, action and note behind an approval or rejection. A missing decisions file is treated as no decisions.

## Packet format

One JSON document, written with sorted keys, two-space indent, UTF-8 and a trailing newline.

```json
{
  "schema_version": "clinic-m3-packet/1",
  "synthetic": true,
  "batch": "batch_b.csv",
  "source_sha256": "<sha256 of the CSV text, as stored in imports.file_sha256>",
  "counts": {"<status>": 0},
  "entries": [ ... ]
}
```

- Exactly one entry per (CSV row, field) for the six importer fields, ordered by `record_id`, then `field`, then `row`.
- `counts` lists every status below, zero included.
- No wall-clock values (`imported_at`, `replaced_at`, import counts) appear in the packet, so it depends only on the source, the review history and the resulting field state.

Each entry has:

| key | meaning |
| --- | --- |
| `record_id`, `field`, `row`, `raw`, `raw_sha256` | the observation in this batch (row numbers count the header as row 1, as M1 does) |
| `status` | one of the statuses below |
| `usable` | `true` only when the current value may be reused without further review |
| `value` | the current value when `usable`, otherwise `null` |
| `source` | `{batch, row, raw}` of the observation the current value came from, or `null` |
| `prior` | for `changed` and `approved`: `{batch, row, raw, value, approved}` of the replaced value from `field_history`, else `null` |
| `reference_value` | for `stale_approval` and `open`: the last stored value, shown for reference only, else `null` |
| `decision` | `{action, reviewer, note, raw_sha256}` of the decision that matches this raw value; for `stale_approval` and `approval_carried_forward` without one, the original approval behind the stored value; else `null` |
| `exception` | `{reason, status}` of this observation's exception, else `null` |

## Statuses

Statuses are derived from the current database state for each observation (record `r`, field `f`, raw `x`, `h = sha256(x)`), checked in this order:

1. **`rejected`**: an exception for (`r`, `f`, this batch, `h`) has status `rejected`. Not usable.
2. **`stale_approval`**: that exception is `open`, and the stored value for (`r`, `f`) carries a reviewer (`decided_by`). The approved value moves to `reference_value`, and `value` is `null`. An approved value is never reported as current while a revision of it is unresolved.
3. **`open`**: that exception is `open` and the stored value, if any, was not reviewer-approved. Not usable.
4. Otherwise a stored value must exist; if none does, the export fails (the database and the CSV disagree).
5. **`approved`**: the stored value came from this observation (same batch and row, same `h`) and carries a reviewer.
6. **`changed`**: the stored value came from this observation and `field_history` holds the value it replaced. `prior` is the latest history row for (`r`, `f`). `prior.approved` is true when an exception for that prior raw value was resolved.
7. **`new`**: the stored value came from this observation and there is no history.
8. **`approval_carried_forward`**: the stored value came from an earlier observation with the same effective value, and carries a reviewer. `source` points to the original observation and `decision` to the original approval.
9. **`unchanged`**: same as 8 without a reviewer.
10. **`superseded`**: the stored value came from a different observation with a different value (for example a later batch, or a later row for the same record in this batch). Not usable; `source` shows where the current value came from.

The effective value of an observation is the accepted decision value when an `accept` decision matches (`r`, `f`, `h`), otherwise the M1-validated value.

`usable` is `true` for `new`, `changed`, `unchanged`, `approved` and `approval_carried_forward`, and `false` otherwise.

## Errors and atomicity

The export exits with status 2, prints one line to stderr naming the problem, and leaves any existing output file untouched when:

- the batch has never been imported (no `imports` row with that file name), including a batch whose only import attempt was rolled back;
- the CSV's sha256 differs from the latest `imports.file_sha256` for that batch, meaning the source changed after import;
- the CSV, database or decisions file cannot be read;
- an observation has neither an exception nor a stored value.

The packet is written to a temporary file in the output directory and moved into place with `os.replace`, so a failure never leaves a partial packet.

## Synthetic fixtures

Hand-written, checked in under `fixtures/m3/`, fictional `SYN-` IDs and 555 numbers.

- **`batch_a.csv`** (record `SYN-101`): an invalid phone and an invalid DOB that a reviewer accepts, a blank last name that a reviewer rejects, and clean first name, visit date and reason.
- **`batch_b.csv`**: `SYN-101` again with the same invalid phone (approval carried forward), a different invalid DOB (stale approval), the same blank last name (rejected), the same first name (unchanged), a future visit date (open, with the old date as reference) and a new reason (changed). `SYN-102` is new, with an invalid phone that a reviewer accepts against batch B (approved).
- **`batch_empty.csv`**: header only.
- **`decisions.json`**: the four decisions above.
- **`expected_packet_batch_b.json`**: the checked-in expected packet.

The flow is: import A, apply decisions by re-importing A (as M1 does), then import B with decisions.

## Acceptance criteria

`make m3` builds the synthetic database from the fixtures, exports batch B, and checks the result byte for byte against `expected_packet_batch_b.json`. It also runs `tests/test_m3.py`, which covers:

1. **Golden packet.** Every status except `superseded` appears in the batch B packet with the documented fields, and `counts` matches the entries.
2. **Lineage.** The `changed` entry links to both the prior (batch A) and new (batch B) observations. The `approval_carried_forward` entry points to the batch A row and the original reviewer. The `stale_approval` entry has `usable: false`, `value: null`, and the approved value only under `reference_value`.
3. **Replay stability.** Re-importing batch B with the same decisions and exporting again gives a byte-identical packet.
4. **Failed import.** A batch C import interrupted mid-batch (the M2 trigger technique) rolls back. Exporting batch B afterwards gives a byte-identical packet, and exporting batch C fails as never imported.
5. **Read-only.** The database file's sha256 is the same before and after an export.
6. **Superseded.** After batch B, exporting batch A marks the fields B replaced as `superseded` with `source` in batch B.
7. **Empty batch.** An imported header-only batch gives a packet with no entries and all-zero counts.
8. **Errors.** An unknown batch and a source edited after import each exit with status 2 and leave an existing output file unchanged.

CI keeps running the existing milestones (`make test m1`, `make m2`) and adds a job for `make m3`. Tests are functional only; there are no benchmarks.

## Known limits

- Batches are identified by file name, as in M1, so two different files with the same name are treated as one batch; the sha256 check catches the case where the file changed.
- `field_history` does not store the reviewer of a replaced value. `prior.approved` is derived from the resolved exception; the reviewer's name for a prior value is not reported.
