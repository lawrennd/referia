# Code Improvement Proposals (CIPs)

## Overview

Code Improvement Proposals (CIPs) are documents that describe proposed changes to the referia codebase. They serve as a way to document design decisions, track progress on implementation, and provide context for code changes.

## Process

1. **Create a New CIP**:
   - Copy the `cip_template.md` file
   - Name it `cipXXXX.md` where XXXX is the next number in sequence
   - Fill in the details of your proposal

2. **Review**:
   - Share the CIP with other developers for feedback
   - Update the CIP based on feedback

3. **Implementation**:
   - Update the CIP with implementation details
   - Mark tasks as complete in the Implementation Status section as you make progress

4. **Completion**:
   - Once all tasks are complete, mark the CIP as completed
   - Add a summary of the changes made

## CIP Status

Each CIP can have one of the following statuses:

- **Draft**: Initial proposal, subject to change
- **Accepted**: Proposal has been accepted and is ready for implementation
- **In Progress**: Implementation is underway
- **Completed**: Implementation is complete
- **Rejected**: Proposal has been rejected

## Current CIPs

- [CIP-0001](./cip0001.md): 
- [CIP-000A](./cip000A.md): Migration from Excel to YAML for referia data files
- [CIP-000B](./cip000B.md): Web Display System — Non-Jupyter Rendering Backend
- [CIP-000C](./cip000C.md): Multi-Config Web Server (Root-Based Path Routing) (In Progress; `--root` and root routing done, `index`/`subindex` query parameters open)
- [CIP-000D](./cip000D.md): LangChain 1.x Migration for LLM Integration (Closed)
- [CIP-000E](./cip000E.md): Web Layer Security Hardening for CodeQL Findings (Closed)
- [CIP-000F](./cip000F.md): Detect, version, and migrate referia config dialects (Closed)
- [CIP-0010](./cip0010.md): Config-driven root as ordinary `_referia.yml` (Pattern A tall store + wide/`flattenKeys` view) + `complete` + tristate filters; retire leaf `current` later (In Progress; backlog created; lynguine 0010 Phase 3 open)
- [CIP-0011](./cip0011.md): Interactive viewer components with shared-field bindings to review (In Progress; REQ-000F; backlog created)
- [CIP-0012](./cip0012.md): Separate soft MPPCA model, figures, and naming (Proposed; extract/embed/seed → CIP-0015; pack → lynguine CIP-0014)
- [CIP-0014](./cip0014.md): Opt-in collapse of viewer markdown headings (Closed)
- [CIP-0015](./cip0015.md): Stateless phrase-extract, embed, and grain-seed compute (Implemented; REQ-0010)
- [CIP-0016](./cip0016.md): Document-level EMD Address compute and Plotly visualisations (Implemented; REQ-0010; row-local after pack)
- [CIP-0017](./cip0017.md): Named-store status in the review interface (Implemented; REQ-0011)
- [CIP-0018](./cip0018.md): Stacked inherit view — ancestor sections above child on one page (Implemented; REQ-0012)
- [CIP-0019](./cip0019.md): Grain methods — sklearn partitions vs soft MPPCA (Implemented; REQ-0010)
- [CIP-001A](./cip001A.md): VQ codebook before lens Assess, with a Brownian projection walk (Implemented; REQ-0010)
- [CIP-001B](./cip001B.md): Jupyter-like kernel/server process split for the web review runtime (Proposed; REQ-0013)
- [CIP-001C](./cip001C.md): Root-owned schedule with sibling Today and Year overviews (Closed; REQ-0014; compressed into `docs/usage/catalog_schedule.rst`; lynguine CIP-0018 for directory bind/exclude)
- [CIP-001D](./cip001D.md): Populate-all as a resumable store write, not a long-lived page request (Proposed; REQ-0010)
- [CIP-001E](./cip001E.md): Formats Part A compare, Part B grounds, and word-list floor as referia stages (In Progress; own-words recode open)
- [CIP-001F](./cip001F.md): Siding: bag-of-words reconstruction of discrete phrase codes (Implemented; copy into `template/` deferred)
- [CIP-0020](./cip0020.md): Windowed inline_list GET: page size, append, or paged (In Progress)
- [CIP-0021](./cip0021.md): Rolling populate-all: batched POST, progress bar, pause (In Progress)
- [CIP-0022](./cip0022.md): Permalink-tree serve mode for Jekyll study pages (Implemented)
- [CIP-0023](./cip0023.md): Multiverse axis picker as a pipeline DAG with expandable parameters (In Progress; REQ-0015 / REQ-0010 / REQ-0020; Phase 1 merged, Phase 2 leftovers dropped; Phase 3, choosing the branches, accepted 2027-01-01, with its branch graph, `choices.yml` and `referia choices` built)
- [CIP-0024](./cip0024.md): Register sidecar product reads as declared interface stores (In Progress; REQ-0003 / REQ-0010 / REQ-0011; enables CIP-0023 Option B)
- [CIP-0025](./cip0025.md): PDF term redaction in review — paper front matter as a term source (Implemented, awaiting validation on the REF corpus; REQ-001A redaction-only; apply → lynguine CIP-001A; extract optional HOW)
- [CIP-0026](./cip0026.md): Refresh referia examples around `referia serve` and numeric compute (Implemented; REQ-0008 / REQ-0004 / REQ-0006)
- [CIP-0027](./cip0027.md): Migrate developer packaging from Poetry to uv (Implemented; parallel to lynguine CIP-001B; REQ-000A)
- [CIP-0028](./cip0028.md): Re-express bound YAML compute; make restricted the sole profile (Closed; REQ-001B; lynguine CIP-001E / vongole CIP-0002)
- [CIP-0029](./cip0029.md): CIP-0021 Phase 3 — inherit lynguine.Compute; compose vongole by registry (Closed)
- [CIP-002A](./cip002A.md): Development compute profile, candidate paths, and unadmitted-compute banner (Implemented; REQ-001B / REQ-000B / REQ-0011)
- [CIP-002B](./cip002B.md): Concurrent populate-all — serial read, pooled pure call, serial write (Implemented; extends CIP-001D; needs a lynguine plan/call/apply CIP)
- [CIP-002C](./cip002C.md): Presence filter — show rows where a field is filled or empty (Implemented; REQ-0017)
- [CIP-002D](./cip002D.md): `referia run` — execute a chained pipeline end to end, by command or button (Implemented; REQ-0010 / REQ-0018)
- [CIP-002E](./cip002E.md): Skip unchanged computes across runs (Proposed; builds on CIP-0030 and CIP-002F; Part 2 needs lynguine and vongole changes)
- [CIP-002F](./cip002F.md): Variant folders — run a pipeline under different parameters (Proposed; depends on CIP-002D)
- [CIP-0030](./cip0030.md): Run records, snapshots and checks between stages (Closed; REQ-0010 / REQ-0011; builds on CIP-002D, shares its record with CIP-002E)
- [CIP-0031](./cip0031.md): Stop a pipeline run — immediately, or after the current batch (Accepted; REQ-0010 / REQ-0018; builds on CIP-002D and CIP-0030)
- [CIP-0032](./cip0032.md): Variant status as data, and primary-only stages (Accepted; builds on CIP-002D / CIP-002F; pairs with lynguine CIP-0037)
- [CIP-0033](./cip0033.md): Keep the LLM cache path stable across directory changes (Implemented; builds on CIP-002B / CIP-002F)
- [CIP-0034](./cip0034.md): Surface stored populate-batch exceptions in logs and run records (Implemented; builds on CIP-002B / CIP-002D / CIP-0030)
- [CIP-0035](./cip0035.md): Address records explicitly in web requests (Proposed; REQ-001C; needs lynguine CIP-0040 for Phase 3)
- [CIP-0036](./cip0036.md): Floor Python at 3.12 and port referia Liquid embedding to Liquid 3 (Implemented; lynguine CIP-0022 cascade)
- [CIP-0037](./cip0037.md): Run slow web work off the event loop, with safe writes (Proposed; REQ-001C / REQ-0018; builds on CIP-0035; needs lynguine CIP-0040)
- [CIP-0038](./cip0038.md): Identity, access and attribution for shared web review (In Progress; REQ-001C / REQ-000B / REQ-001F; builds on CIP-000E / CIP-0039)
- [CIP-0039](./cip0039.md): Per-session review state and edit journal (Accepted; REQ-001C; builds on CIP-0035)
- [CIP-0040](./cip0040.md): Split the web routes and reviewer modules along state boundaries (Implemented; prepares for CIP-0035 and CIP-0037 to CIP-0039; pairs with lynguine CIP-0030)
- [CIP-0041](./cip0041.md): Lint and static type checks for referia (In Progress; style rules and formatting remain; pairs with lynguine CIP-0042)
- [CIP-0042](./cip0042.md): App-declared localhost routes on `referia serve` (Proposed; REQ-001D)
- [CIP-0043](./cip0043.md): Independent scoring by several reviewers (Accepted; REQ-001C; builds on CIP-0038 / CIP-0039)
- [CIP-0044](./cip0044.md): Choose where a compute goes by who owns the value (In Progress; REQ-0011 / REQ-000C / REQ-001C; simplifies CIP-0035 Phase 3)
- [CIP-0045](./cip0045.md): A pipeline page — see and run every branch of a study (In Progress; REQ-001E; builds on CIP-002D / CIP-002F / CIP-0031 / CIP-0032; takes over CIP-0023's front-page map; steps 1 to 3 done, with the branch graph; its Choices view is in CIP-0023 Phase 3)
- [CIP-0046](./cip0046.md): Give each run and page a date, and record it (In Progress; REQ-0021 / REQ-0014; builds on CIP-0030; needs lynguine CIP-0044)

## Creating a Good CIP

A good CIP should:

1. Clearly state the problem being solved
2. Explain the proposed solution in detail
3. Consider alternative approaches
4. Address backward compatibility
5. Include a testing strategy
6. Provide a clear implementation plan
7. Consider potential drawbacks or risks 
