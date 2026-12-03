# Implemented historical import contract (0.3.0 PR 6)

This document specifies the implementation of ADR 0012 and supersedes the
proposed details of [the original layout reference](competition-import.md).
The application HTTP API, FDS import document, FDS immutable snapshot and
native wire contract are independently versioned. No native execution occurs.

## Formats and exact values

The supported formats are `fds-json-v1` and
`fantacalcio-calendar-xlsx-v1`. All readers return the same immutable typed
source candidate. Source identities are distinct from persisted team UUIDs.
A source document is the complete historical calendar and score matrix, not a
partial update or an immutable revision export. No source URL is fetched.

The FDS JSON import root requires `format_version: 1`, `season_start_year`,
`teams`, `rounds` and `scores`. Optional `reported_results`, `rules` and
`sporting_policy` may be omitted (existing configurations are preserved).
Unknown fields, duplicates, floats, implicit coercion, null values and malformed
UTF-8 are rejected. Object ordering and array submission order are immaterial
except the semantic ordering of goal thresholds and sporting criteria.
Integer tenths are used for all scores. Example:

```json
{
  "format_version": 1,
  "season_start_year": 2026,
  "teams": [
    {"source_id":"a","name":"Synthetic A"},
    {"source_id":"b","name":"Synthetic B"}
  ],
  "rounds": [{"league_ordinal":1,"serie_a_matchday":4,
              "fixtures":[{"home_id":"a","away_id":"b"}]}],
  "scores": [
    {"team_id":"a","serie_a_matchday":4,"points_tenths":665,"status":"FINAL"},
    {"team_id":"b","serie_a_matchday":4,"points_tenths":700,"status":"FINAL"}
  ],
  "reported_results":[{"serie_a_matchday":4,"home_id":"a","away_id":"b",
                       "home_goals":1,"away_goals":2}],
  "rules":{"mode":"preset","preset":"crd-default-v3.1.4"},
  "sporting_policy":{"mode":"native_reference"}
}
```

Rules and sporting policy use the tagged complete configurations from the
competition API. A JSON document can preserve unknown policies by omitting the
field; clearing a configured policy is a separate explicit domain operation.
Source IDs and display names are bounded by 255 UTF-8 bytes. JSON IDs are
opaque case-sensitive strings. XLSX uses original exact display-name strings as
source IDs, trimming only the destination display name. Ambiguous source
identities fail complete round participation validation. Team names alone
never authorize automatic identity resolution.

The XLSX adapter accepts the documented single visible `Calendario` sheet,
paired merged headers and one external league hyperlink at A2. Recognize the
provider hostname and matching displayed URL, but discard that URL entirely.
The workbook must use the supported OOXML package members and relationships.
The numeric cell's original XML lexical representation is checked before
conversion to integer tenths; openpyxl's binary float is not used as the
source of truth. No formulas, cached formula values, date/error/boolean cells,
nonzero pending scores or extra populated cells are accepted. A reported 0-0
with zero scores is finalized, distinct from `-` and pending zero scores.
Reported goals remain observations; they are not evaluated by Python.

## Transport and confirmation

All four routes are owner-scoped under `/api/v1/competitions/{competition_id}/`:

| Method | Path | Semantics |
| --- | --- | --- |
| POST | `imports/preview/` | Inspect source and optionally resolve a plan |
| POST | `imports/apply/` | Atomically apply a confirmed preview |
| GET | `imports/` | Paginated metadata-only effective import history |
| GET | `imports/{import_id}/` | Read private evidence of an effective import |

Both POST endpoints require `X-Expected-Source-Version`, session authentication
and CSRF. Use plain CRLF multipart form-data with one `file` part and one
`metadata` text part containing a strict UTF-8 JSON object. No duplicate,
additional, nested or transfer-encoded parts. Reject malformed or duplicate
outer Content-Type parameters and malformed part headers. The original filename
and MIME label are not trusted. Ordinary JSON and aggregate score/calendar limits remain
16 KiB and 256 KiB. Multipart transport is limited to 2 MiB with an explicit
Content-Length, and metadata to 64 KiB. Request buffering is checked before
DRF session authentication can trigger Django's POST/CSRF parser; exact raw
metadata bytes are validated independently to avoid replacement decoding.
Deployment must also impose a 2 MiB transport-level limit, including any ASGI
server buffering before Django receives the request. This is not a hard
network/worker timeout or a claim that arbitrary multipart syntax is supported.

For preview, metadata is `{"format":"fds-json-v1"}` (or XLSX format).
The response contains source counts and exact-name suggestions. An omitted
mapping never assigns identities or returns an apply token. Resubmit with a
complete `mapping` object, e.g. `{"a":null,"b":null}` for confirmed creation,
or strings containing existing competition-local UUIDs. All existing team
identities must be preserved; new members are allowed only in draft without a
calendar. A mapped existing team keeps its existing display name. Rename through
the separate team API if desired. The preview reports effective differences,
including every changed finalized observation and compatibility warnings. It
issues a signed, stateless 900-second token only for a valid resolved plan.

To apply, resubmit the exact original file bytes, format and mapping together
with `preview_token`, `confirm_score_basis:true` and
`confirm_result_status:true`. If the preview proposes a finalized correction,
require `confirm_corrections:true` and a nonempty `correction_reason` (maximum
500 characters). If the season differs, only an editable draft with no calendar
may change it, and `confirm_season_change:true` is required. The signed binding
contains actor, competition, source version, format, file SHA-256, canonical
mapping digest and plan digest. Reparse and rebuild the plan under the existing
aggregate lock; reject tampered, expired, different-file or stale requests.
The plan allocates actual new UUIDv4 identities only upon successful application;
preview allocations are transient and not part of the signed plan. A preview is
not a reservation of a particular team UUID or a persisted upload.

New successful effective imports return 201 and Location; exact repeat with
unchanged effective content and provenance returns 200 with the prior record.
A new file digest is new evidence even if computational values agree. All
changes, including roster additions, calendar reconciliation, scores, explicit
configuration, confirmation and provenance, occur in one transaction and
advance the aggregate source version once. Invalid changes or any later error
roll back everything. Completed and archived competitions cannot import.
Final-bearing rounds cannot be removed or remapped. Existing calendar/fixture
IDs survive unchanged records. Finalized score corrections use the existing
per-cell audit model. No automatic revision is created.

## Provenance

`CompetitionImport` is an append-only-through-services history of effective
imports. It retains source digest and format, captured source version, actor,
timestamp, resolved team mapping, original calendar, scores, reported results
and confirmations. It does not retain raw bytes, file names or provider URLs.
A deletable draft without revisions can be deleted together with its history.
The operational import history is not a privileged database tamper-proof log.

The existing immutable FDS snapshot v1 `provenance.imports` array now permits
zero or one version-1 evidence record. A revision freezes only the latest
effective import's observations matching the current season, directed calendar
and exact score values/status. A manual correction removes the affected score
from that evidence projection; a reported result survives only when both
scores and the original directed fixture still match. Superseded evidence
remains in relational history. This does not claim that the latest file
independently attests to any subsequently edited source values. Empty evidence
is byte-identical to the previous v1 representation, and existing stored
snapshots are never rewritten. Include only source evidence, not import actor,
timestamp or captured source version, in the canonical snapshot digest.

## Resource and security limits

| Resource | Bound |
| --- | ---: |
| XLSX compressed | 1 MiB |
| FDS JSON | 512 KiB |
| Multipart body / metadata | 2 MiB / 64 KiB |
| Expanded ZIP / member | 8 MiB / 4 MiB |
| Members / expansion ratio | 64 / 200:1 |
| Worksheet count / dimensions | 1 / 256 by 11 |
| Stored cells / merged ranges / shared strings | 4096 / 128 / 4096 |
| XML elements per member / depth / attributes per node | 32768 / 32 / 32 |
| XML text and attribute bytes | 2048 |
| Parsing deadline | 5 seconds (cooperative monotonic checkpoints) |

The allowlist is narrower than the general OOXML standard. ZIP members are
streamed in bounded chunks and checked against both declared and observed
expanded sizes. Every XML member is parsed using defusedxml, with DTDs,
entities and external resource resolution forbidden; verify manifest and
relationship structure before invoking openpyxl in read-only mode with
`data_only=False` and `keep_links=False`. Require bounded coordinates and
reject unexpected structures. The deadline is cooperative, not preemptive
process isolation; enforce independent worker/request limits at deployment.
No external workbook references, macros or arbitrary spreadsheet layouts.

## Dependencies and verification

Runtime: openpyxl 3.1.5 (MIT) and defusedxml 0.7.1 (PSF license).
Development: matching types-openpyxl and types-defusedxml packages.
Regenerate uv.lock and audit the resolved dependency graph before merging.
Use synthetic workbook data only in the repository tests. The container's
standalone parser tests exercise actual installed openpyxl and defusedxml;
run the locked static, property, PostgreSQL and HTTP suites independently.
Benchmark the entire secure parser, not merely workbook reader latency.
The measured synthetic reference and maximum cases are approximately 22 and
42 ms on the implementation container (Python 3.13.5, Linux x86-64);
these are not portable end-to-end latency guarantees.
