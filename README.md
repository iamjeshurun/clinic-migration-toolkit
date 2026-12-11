# clinic-migration-toolkit

A replayable importer for transcribed paper clinic records, with field-level provenance, validation exceptions and reviewer decisions, demonstrated on **synthetic data only**.

**Attribution.** The 250+ paper records migrated to SQLite, with 99% audited field accuracy, are results of the original Good Samaritan Clinic internship. That work and its data are not in this repository. This toolkit is an independent public re-creation; every number it reports comes from its own synthetic fixtures.

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
PATH=.venv/bin:$PATH make test
PATH=.venv/bin:$PATH make m1   # reports/m1.json, reports/exceptions.csv, reports/decisions.json
```
