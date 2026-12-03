# Historical competition import contract

**Status:** historical layout and design reference. See the [implemented PR 6
contract](competition-import-v1.md) for precise limits, routes and formats.
See [ADR 0012](../adr/0012-authorized-competition-import.md). This reference
was established from the maintainer-supplied `Calendario_2026-2027.xlsx` export.
The original workbook and its private league identifiers are not repository
fixtures; reproduce the structure with synthetic names, links and scores.

## Supported inputs

Support a versioned canonical FDS JSON representation and exactly the provider
calendar XLSX layout below. Manual entry remains available through the same
validated domain services. Do not add generic XLS, CSV, macro-enabled workbooks,
remote URLs, provider credentials or scraping. The FDS import schema is
application-owned; it is not the CRD request envelope or a result document.
The implemented [v1 format contract](competition-import-v1.md) specifies its
version, fields, examples and rejection of unknown fields.

## Observed provider layout

The workbook contains one worksheet named `Calendario`, with title in merged
A1:K1 (`Calendario 2026/2027`) and source league URL in merged A2:K2. Row 3
is empty. A sequence of paired round blocks begins at row 4. For each block,
A:B and C:E are merged headers in the left half, G:H and I:K in the right half.
The headings are `Nª Giornata lega` and `Mª Giornata serie a`. Column F is a
separator. Each following fixture row has five meaningful fields per half:

| Field | Left round | Right round |
| --- | --- | --- |
| Home team display name | A | G |
| Home fantasy points | B | H |
| Away fantasy points | C | I |
| Away team display name | D | J |
| Reported result | E | K |

The next paired headers occur after the fixtures of the previous pair. Parse
headers and validate complete blocks rather than assuming the five fixtures
or six-row stride of the sample. An odd number of rounds leaves the right half
of the final block empty. Do not infer team identities from position. Require
unambiguous headers, order, block shape, complete participation and a consistent
roster. Reject ambiguous or unsupported layouts rather than guess. Exact
supported variations (e.g. number of teams) require synthetic test coverage.
Ignore only expected empty/style cells; do not silently drop populated extra
rows or columns. Merged header anchors provide the labels; do not treat merged
empty cells as missing data.

Observed sample facts (not global provider guarantees):

| Observation | Value |
| --- | ---: |
| Populated bounding range | A1:K111 |
| Distinct team names | 10 |
| League rounds | 1–35 |
| Serie A matchdays | 4–38 |
| Fixtures per round | 5 |
| Total fixtures | 175 |
| Fixtures with reported results | 40 |
| Fixtures with `-` result | 135 |
| Scores associated with reported results | 80 |
| Pending zero score cells | 270 |
| Contiguous reported-result prefix | 8 rounds |

Each round in the sample contains the same ten distinct teams once each. There
are no worksheet formulas. The source URL is a hyperlink relationship; never
follow it. The workbook contains no stable team UUIDs, owner identifiers,
scoring rule configuration, or proof of whether reported fantasy scores include
home advantage or other opponent-dependent adjustments.

## Field mapping and score semantics

Map title season to the target seasonal competition and require confirmation
if it differs. Store source league URL only as optional private provenance;
never use it as an authentication credential or fetch target. Preserve league
ordinal and mapped Serie A day from the headers; do not assume a fixed offset.
Resolve each source team name to an existing competition-local UUID through
an explicit one-to-one mapping. A draft import may propose creation of new
teams with server-issued UUIDs; require confirmation. Preserve existing UUIDs
on re-import and rename only explicitly. Reject duplicate/ambiguous identities
and mismatched rosters. Never infer a match using fuzzy name similarity alone.

For a reported result of the form `homeGoals-awayGoals` with nonnegative integer
goal counts and two valid numeric scores, the proposed interpretation is FINAL
for both observations. The exact `-` marker with both numeric scores zero is
PENDING for both. A reported `0-0` result with zero fantasy points must not be
classified as pending. Reject malformed goals, missing points or nonzero pending
placeholders unless a separately documented provider variation is supported.
Treat numeric cells as exact decimals, convert without rounding to integer
tenths, validate range, and reject booleans, date cells, formulas, errors,
non-finite values and precision finer than a tenth. Never infer finalized
status from a nonzero number alone. The user must confirm the interpretation
of results before applying imported data; provider finality is not independently
verified by the file.

The original reported goals are optional provenance/observations, not the score
input to CRD. The raw exported fantasy scores also require score-basis
confirmation: if a home bonus or another opponent-dependent adjustment is
already included, reapplying it during native resolution would bias the
experiment. Require the owner to confirm scores are suitable pre-adjustment
observations or provide explicitly validated corrections and retain their
provenance. Do not silently subtract an assumed home bonus, reverse-engineer
rules from the goal results or compute standings in Python. Rules must be
entered or explicitly selected as a complete confirmed preset. A draft may
retain unresolved provenance; activation and valid revision freezing require
resolution. Native comparison of reconstructed results with reported goals is
a future integration check, not a guarantee inferred from the workbook.

## Preview and atomic application

Parse an upload to a bounded typed candidate with explicit errors, source digest,
format/version, counts, score states and mapping proposals. Preview does not
mutate competition source data. Require owner authorization both at preview
and apply. Bind the confirmed candidate to the exact source file/digest, owner,
competition and expected source version. The implemented signed, short-lived
preview binds the source and confirmed plan; apply re-parses and verifies the
source digest. See the
[transport contract](competition-import-v1.md).

Apply under the same aggregate lock as other source mutations. Validate all
candidate records before writing. An initial import or explicit replacement
must preserve referential integrity and existing revisions. A repeated import
with identical effective content/mapping should not duplicate teams, fixtures,
scores or revisions. Preview corrections, additions, removals and conflicts;
never silently replace existing final observations with pending placeholders.
Require explicit confirmation for destructive corrections; reject stale
versions with 409. Roll back the entire operation on any failure. Preserve
source/provenance metadata and a stable digest without exposing raw uploads in
logs, public exports or error messages.

## Upload security and resource limits

Do not increase the ordinary 16 KiB JSON parser limit. Implement a dedicated
bounded import endpoint; choose, document and test exact limits before exposing
it. Bound compressed upload bytes, decompressed ZIP size, member count, per-file
size, XML parsing/worksheet cells, text lengths and processing time. Apply FDS season-specific
roster/round/score bounds before allocating domain records (34 or 38 matchdays,
at most 20 teams; see [historical bounds](competitions.md#historical-matchday-bounds-g4)). Reject encrypted,
malformed, traversal, duplicate-member, bomb-like or unsupported packages;
prevent XML external entities and external resource resolution. Do not execute
macros, evaluate formulas, follow hyperlinks or load external workbook links.
Validate actual content, not filename or MIME alone. Use a maintained XLSX
reader with pinned dependencies, audit it, and ensure temporary files are
isolated and deleted. The source file must not be checked into this repository
or retained beyond a documented private policy by default.

## Required synthetic regression cases

Include a structurally equivalent 10-team/35-round workbook with synthetic
identities and a smaller odd-round example, matched day mapping, variable team
count, a zero-final result, pending placeholders, decimal edge cases, invalid
headers, incomplete blocks, duplicate teams, unknown names, malformed results,
missing cells, nonzero pending values, malicious formulas and excessive ZIP/XML
resources. Assert the parsed fixture direction and exact score matrix, and
exercise import preview/apply isolation, stale preview rejection, idempotency,
explicit corrections, transaction rollback, authorization and preservation of
prior snapshots. See [milestone acceptance](../verification/competition-0.3.0.md).
