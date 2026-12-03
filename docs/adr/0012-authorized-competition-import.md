# ADR 0012: Authorized competition imports

**Status:** Accepted 2026-11-28; implemented in PR 6, hardened and verified in
PR 7. See the [implemented transport and format contract](../architecture/competition-import-v1.md)
and [security review](../verification/competition-security-review-0.3.0.md).

## Context

Users need to reconstruct existing league data without manually entering every
fixture and score. The maintainer supplied a Fantagazzetta/Fantacalcio.it calendar
XLSX export as the exact format reference. It combines paired round blocks,
team names, fantasy scores, reported goals and explicit Serie A mapping, but
contains no authoritative scoring rules or score-adjustment metadata.

## Decision

Support manual API entry, a versioned canonical FDS JSON import and the exact
Fantagazzetta calendar XLSX layout described in the
[import contract](../architecture/competition-import.md). No arbitrary CSV,
spreadsheet layouts, provider account credentials, scraping or remote URL
retrieval are included. Import only data the owner is authorized to use;
keep it private and do not redistribute the source workbook or live league
identifiers in repository fixtures.

Use bounded local parsing, an explicit preview with team/round mapping and
score-basis confirmation, then an atomic application against the expected
competition source version. Reject ambiguous mappings, conflicting duplicates,
unsupported layouts and stale previews. Re-imports must preserve existing team
UUIDs and identify changes; never silently replace a team's identity by name.
Record source format, digest, provenance, confirmed score basis and relevant
provider observations; no imported link is dereferenced. Reported goal results
are source observations, not calculated native outputs. Scoring rules must
be supplied or explicitly selected separately.

## Consequences

A dedicated bounded import interface is required; do not raise the ordinary
16 KiB JSON request limit globally. Choose and lock the XLSX reader during the
import PR, review its security and licensing, and use synthetic test workbooks
with the observed layout. Implementation must establish resource limits and
safe error contracts before accepting uploads. Only the documented provider
layout is supported; changes in export shape require explicit new tests and
versioned adapter behavior.
