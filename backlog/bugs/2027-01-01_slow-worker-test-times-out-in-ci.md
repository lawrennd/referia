---
id: "2027-01-01_slow-worker-test-times-out-in-ci"
title: "The test for a worker that is slow to end fails on slow machines"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "bugs"
related_cips: ["0045"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- tests
- ci
- pipeline
---

# Bug: The test for a worker that is slow to end fails on slow machines

## Description

`test_worker_that_is_slow_to_end_is_not_killed` came with PR 233, and has failed in most runs on
`main` since. The process is stopped with `SIGTERM`, so its exit code is -15 and not 0.

The test starts a process that takes two seconds to end, and checks that `StateWorker` waits for it.
`StateWorker` waits up to 10 seconds. But the test closes the worker as soon as the process is
launched, so the 10 seconds also have to cover starting Python and importing the test module. From
launch to end takes about 6 seconds on a laptop, and appears to take more than 10 in CI.

The fault is in the test. `StateWorker` is not at fault: it stops a process that does not end.

## Acceptance Criteria

- [x] The test waits for the process to be running before it closes the worker
- [x] It passes when the process takes longer than 10 seconds to start
- [x] It still fails if `StateWorker` waits for only one second, which is the fault it guards against
- [x] The limit in `StateWorker` does not change
- [ ] Merged to `main`

## Related

- CIP: 0045

## Progress Updates

### 2027-01-01

Found when the tests failed on `main` after PR 233.

### 2027-01-01 (fix)

The stand-in process now says when it has started, and the test waits for that before it closes the
worker. With nine seconds added to the start, the old test fails as it does in CI and the new one
passes. With the limit in `StateWorker` cut to one second, the new test fails, as it should.
