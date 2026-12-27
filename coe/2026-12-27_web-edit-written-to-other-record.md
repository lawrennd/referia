---
id: "2026-12-27_web-edit-written-to-other-record"
title: "Side-by-side web edits were written to the record another tab had opened"
class: 2
owner: "Neil D. Lawrence"
status: "Analysed"
created: "2026-12-27"
last_updated: "2026-12-27"
incident_date: "2026-12-26"
spawned_cips: ["0035"]
spawned_backlog:
  - "2026-12-26_web-writes-use-shared-cursor"
  - "2026-12-26_cip0035-read-by-index"
spawned_requirements: ["001C"]
tags:
  - coe
  - web
  - reviewer
  - concurrency
  - data-integrity
---

# CoE: Side-by-side web edits written to another record

> **Correction of Error** (CIP-0016). CoEs are orthogonal to the WHY→WHAT→HOW→DO
> hierarchy. They examine where the hierarchy broke and produce items at the appropriate
> level to fix it. The CoE itself does not implement fixes — it produces outputs (CIPs,
> backlog tasks, requirements, tripwires) that are implemented separately.
>
> Blameless: focus on process, tooling, and design — not people.

## Summary

The web reviewer keeps one current record per review, shared by every tab and
browser. In the side-by-side layout, an edit did not say which record it was for,
so it was written to whichever record had been opened last. The page reported
"Updated" and Save reported no conflict. The defect was found by reading the code.
No affected study is known, but the fault leaves no trace, so past data cannot be
assumed clean. Recurrence prevention: every record-level write names its record,
and the server refuses one that does not (CIP-0035 Phase 1).

## Severity

**Class**: 2 (behaviour seen by users of a running server)

**Blast radius**: Any side-by-side review open in more than one tab or browser on
one `referia serve` process, since the web interface was added on 2026-07-13. This
covers field edits, viewer controls, Plotly clicks, single-record populate,
generate-document, edit-pdf and redact-pdf. `inline_list` rows were not affected.

## Impact

An assessment could be stored against the wrong record, replacing the value already
there, while the intended record kept its old value. No real case has been
identified. Whether any stored study is affected is **not known**.

## Timeline

- 2026-07-13 — CIP-000B adds the field route, with one server-side current record
- CIP-000C — records that concurrent sessions on one server share state, as an
  accepted first step
- 2026-10-11 — CIP-0010 adds `index` to `inline_list` posts, because many records
  share one page. The side-by-side layout is left as it was
- 2026-12-26 — review of simultaneous use finds the defect by reading the code;
  backlog task and CIP-0035 are written
- 2026-12-27 — reproduced in a two-client test and in Chrome; fixed

## Evidence / metrics

- Two-client test on the old code: tab A shows record 1, tab B opens record 2, and
  A's edit is stored on record 2
- Two Chrome tabs on the old code: two edits made on record 1 are saved to records
  2 and 3
- Request body before: `comment=...&note=...`, with no record
- Run on the old code, 25 of 33 new test cases failed; the other 8 describe
  behaviour that was already correct

## What happened

The server used its shared current record as the address of a write, although the
page that made the write could be showing a different one.

## Incident questions

### Detection

1. **When did you learn there was impact?**
   - The defect was found on 2026-12-26. No impact on real data has been confirmed.
2. **How did you learn there was impact?**
   - By reading the code while asking what simultaneous users would need.
3. **How can we reduce the time-to-detect in half?**
   - Test the web app with two clients. Every earlier test used one.

### Diagnosis

4. **What was the underlying cause of the impact?**
   - Server state was used as an implicit address for writes.
5. **Was an internal activity underway during the incident?**
   - No.
6. **How can we reduce the time-to-diagnose in half?**
   - Name the record in the response to an edit and in the log, so a mismatch is
     visible.

### Mitigation

7. **When did impact return to pre-incident levels (or when will it)?**
   - When the fix is released and running servers are restarted.
8. **How does the owner know the system/process is properly restored?**
   - `tests/test_web_record_address.py` passes. A page loaded before the upgrade is
     refused with a request to reload.
9. **How did you determine where and how to mitigate?**
   - Compared the `inline_list` posts, which carry `index`, with the side-by-side
     posts, which did not.
10. **How can we reduce the time-to-mitigate in half?**
    - Until a fix is running, use one tab per review and one reviewer per server.

## 5 Whys

1. **Why** was an edit stored on the wrong record?
   - Because the server wrote it to its current record, which another tab had
     changed.
2. **Why** did the server use its current record?
   - Because the side-by-side page did not say which record it was showing.
3. **Why** did the page not say?
   - Because the web reviewer took over the current-record model of the Jupyter
     interface, where one kernel serves one page.
4. **Why** was this not corrected when `inline_list` began to send `index`?
   - Because the index was added to tell rows on one page apart. It was not seen as
     something every write needs.
5. **Why** did nothing show the fault afterwards?
   - Because CIP-000C recorded shared state as an accepted limitation without saying
     that it could misplace an edit, no requirement covered it, and no test used two
     clients.

## Traceability artifacts missing or incorrect

- CIP-000C accepted shared state without naming the data-integrity consequence
- No requirement said that an edit must reach the record it was made on; REQ-001C
  now does
- No test opened two pages on one server

## Follow-up outputs

### Backlog tasks

- [x] Writes name their record — owner: Neil D. Lawrence —
      `backlog/bugs/2026-12-26_web-writes-use-shared-cursor.md`
- [ ] Reads and panel refreshes name their record — owner: Neil D. Lawrence —
      `backlog/features/2026-12-26_cip0035-read-by-index.md`

### CIPs

- [ ] CIP-0035: Address records explicitly in web requests (Phase 1 done)

### Requirements

- [ ] REQ-001C: Several reviewers can use one web review at the same time

### Checking existing data

- [ ] Decide whether any past study needs checking — owner: Neil D. Lawrence.
      Candidates are side-by-side reviews done in more than one tab or by more than
      one person. A misplaced edit sets `<field>_modified` on the wrong record, so
      look for records modified out of the usual order, and compare with version
      history where there is one. This can suggest cases but cannot prove a study
      clean

### Validation tripwires

- [x] Test: an edit from one tab reaches its own record after another tab moves on
- [x] Test: a record-level write that names no record is refused
- [x] Test: populate, generate-document, edit-pdf and redact-pdf run on the page's
      record

## Checklist

- [x] Severity class assigned
- [x] Single-threaded owner named
- [x] Summary written (stand-alone)
- [x] Impact documented
- [x] Timeline documented
- [x] Incident questions answered
- [x] 5 Whys completed
- [x] Missing/incorrect traceability artifacts identified
- [x] Follow-up outputs listed with owners (and created)
- [x] CoE status updated to Analysed once outputs are created
- [ ] CoE status updated to Closed once outputs are implemented
