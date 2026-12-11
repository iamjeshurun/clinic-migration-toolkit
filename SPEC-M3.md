# Clinic migration toolkit · M3 proposal

Status: proposal for review. M1 and M2 already cover provenance, reviewer decisions, and replay after a failed import. This milestone proposes a handoff for a downstream operator who needs to see which fields are safe to reuse and which need review.

## Scope

Produce a deterministic JSON reconciliation packet from the synthetic SQLite import. For a selected batch, report changed fields, carried-forward approvals, rejected fields, and open exceptions. Link each entry to its record, field, source batch, source row, and the applicable decision or exception. Mark a previously approved value as stale when an invalid revision remains unresolved, even when the previous value is still available for reference.

The consumer is a second reviewer checking the next import. Use the existing SQLite schema where possible. The first version is a read-only export. FHIR, network delivery, real clinic data, and production integration are outside this proposal.

## Acceptance criteria

1. `make m3` runs the end-to-end synthetic import and verifies the export against a checked-in expected packet. The packet has a schema version, requested batch, deterministic ordering, and an explicit status per field.
2. A replaced value is traceable to both the prior and new observations. An unchanged approval carries its original decision provenance. A revised invalid value is flagged as open and cannot be represented as an approved current value.
3. Export before and after an identical replay gives byte-identical packets. An injected failed import leaves the last valid packet reproducible. Export itself makes no database changes.
4. An unknown batch fails with a clear error and leaves no partial export. CI runs the existing milestones as well as `make m3`.

## Synthetic test data plan

Start with a small fictional batch using generated IDs and fake values. Include one approval, one rejection, and one clean field that later changes. In the second batch, preserve one approved raw value, replace a different value, and submit an invalid revision for a previously approved field. Add a second record so an injected mid-batch failure can prove rollback before retry. Check exact packet content, the stale-versus-open distinction, source-row lineage, and replay stability. Include an empty-result batch and an unknown-batch case.

## Decision for review

Confirm that the downstream reviewer handoff is the intended M3 scope and that JSON is suitable. A FHIR milestone would need a named downstream consumer and a resource/profile contract.
