---
id: "2026-12-27_row-records-lost-mid-stage"
title: "A run that dies mid-stage leaves saved rows without correct records"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0030", "002E"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- provenance
- pipeline
---

# Task: Write row records after each batch of a run

## Description

A pipeline run saves the stores after every batch, but wrote row records once,
when the stage finished. A run that died in between left rows with no record.
After `--refresh` it left new values beside the records of the old ones.

A later run skips filled rows, so the missing records were never filled in.
Under CIP-002E, a new value beside an old record would look like a reviewer edit.

A batch whose flush failed also lost its records, even when the stage saved
later.

Page populate-all already writes its records after each batch.

## Acceptance Criteria

- [x] A run that dies mid-stage has a record for every row in the batches it finished
- [x] A `--refresh` run that dies mid-stage leaves no old record beside a new value from those batches
- [x] No record is written for a value that is not on disk, including when a flush saves only the cache stores
- [x] A record that could not be written is retried after the next batch and when the stage saves

## Implementation Notes

`_write_saved_records` in `pipeline_run.py` writes the pending records after
each successful flush. `records_saved_by_flush` in `runner.py` holds back those
with a field the flush did not save.

Each write rewrites the stage's record file. With 24,000 rows on file that
takes about 25 ms.

**Not covered**

- The stores and the record file are two writes. A crash between them can still
  leave one batch without correct records. CIP-002E can close this by writing
  the intended output hash before the stores are saved.
- Page populate-all does not hold back records after a cache-only flush.

## Related

- CIP: 0030, 002E

## Progress Updates

### 2026-12-27

Task created and completed. Tests are in `tests/test_cip0030_row_records.py`.
