# Clinic migration toolkit · status

## M1 · replayable import with provenance, exceptions and reviewer decisions: done (December 11, 2026)

- **Synthetic data:** `src/clinic_toolkit/generate.py`, seed 7, fictional names and 555 numbers. Batch 1 has 260 records with about 6% transcription faults: blank DOB, impossible DOB, bad phone, future visit, blank name. Batch 2 revises 25 records and adds 10.
- **Importer:**
  - Every stored value keeps its batch, row, column and raw value.
  - Invalid fields go to `exceptions` with a reason.
  - A reviewer decision applies only to the exact raw value it was made against, matched by sha256. A revised source value goes back to review instead of being silently overridden.
  - Replaced values keep their history.
  - Re-importing a batch is idempotent.

`make m1` passed:
- **Batch 1:** 260 rows, 1,537 field values stored, 23 exceptions.
- **Reviewer decisions:** 2 accepted corrections and 1 rejection, all applied.
- **Identical replay:** 0 stored, 0 replaced, 0 new exceptions.
- **Batch 2:** 23 fields replaced, each with a history row.
- **Exceptions at the end:** 20 open, 2 resolved, 1 rejected.

`make test`: 4 pytest tests pass.

Next (L3): compare a full re-import with correction-aware replay after partial imports and revised records. That means showing which fields changed, whether approved decisions survived, and which conflicts needed review. FHIR export only if a concrete interoperability workflow needs it.

## M2 · correction-aware recovery

`make m2` runs a synthetic interrupted import, checks rollback, compares replay with a clean rebuild from the same source and review history, and prints the changed field and conflict. While a revised source value is unresolved, the previous approved value retains its original provenance. The new value has its own open exception.

[PR #2 functional CI](https://github.com/iamjeshurun/clinic-migration-toolkit/actions/runs/48722219331) passed `make test m1 m2`. M1 now has a standalone CI job for `make test m1`. The M2 job runs `make m2` to verify interrupted and correction-aware replay.
