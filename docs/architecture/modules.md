# Module boundaries and logical data model

**Status:** logical module boundaries. Accounts, competitions and private
REST resources are implemented through 0.3.0. Integration, experiments, workers,
publication and frontend are planned. Names and relationships below are logical,
not Django model definitions, table names or frozen HTTP contracts. See the
[competition architecture](competitions.md) for the implemented source model.

## Application modules

| Module | Owns | Does not own |
| --- | --- | --- |
| Accounts | Identities, authentication and access policy | Native computation |
| Competitions | Competition ownership, team identities, original fixtures, scores, rules and revisions | Simulation algorithms |
| Integration | CRD request/response types, serialization, transport, error mapping | Persistence and HTTP views |
| Experiments | Configuration, lifecycle, results, provenance and retained examples | HTTP/UI rendering |
| Workers | Job dispatch, bounded execution and recovery | Authoritative experiment state outside the database |
| Publication | Explicit public projections and export authorization | Private competition mutation |
| API / frontend | User-facing commands, reads and presentation | Direct native execution from browser requests |

Keep domain and application services independently testable; a view or task
should invoke them rather than duplicate business rules. The selected identity and REST conventions are recorded in
[ADR 0007](../adr/0007-identity-and-authentication.md) and
[ADR 0008](../adr/0008-rest-api.md). Exact domain model fields, API routes
and migration details belong to the implementation milestones. Start with a modular monolith; avoid splitting each
logical module into its own deployed service.

## Logical records

```mermaid
erDiagram
    COMPETITION ||--o{ REVISION : versions
    REVISION ||--|{ TEAM_SNAPSHOT : includes
    REVISION ||--|{ ROUND : includes
    ROUND ||--|{ FIXTURE : includes
    REVISION ||--|{ SCORE : includes
    REVISION ||--o{ EXPERIMENT : supplies
    EXPERIMENT ||--o{ EXECUTION : attempts
    EXPERIMENT ||--o| RESULT : produces
    RESULT ||--o{ CALENDAR_EXAMPLE : illustrates
    RESULT ||--o{ PUBLICATION : exposes
```

| Record | Required concept |
| --- | --- |
| Competition | Owner/access policy, stable identity, editable source data |
| Revision | Immutable team identities, original directed fixtures, Serie A matchday mapping, scores, scoring rules and provenance |
| Experiment | Reference to one revision, scope, effective configuration and seed; separate from execution attempts |
| Execution | Attempt identity, timestamps, worker status, engine identity and bounded diagnostics |
| Result | Historical baseline, accepted/requested counts, completion reason and aggregate statistics |
| Calendar example | Stored display fixtures and standings, generation or selection provenance and replay recipe when available |
| Publication | Explicit authorization, selected result, public projection and consistent anonymization |

A revision preserves the exact historical inputs, not references to mutable rows
that can change silently. The original competition may evolve without changing
prior experiment inputs. The private competition lifecycle and deletion
constraints are implemented in 0.3.0. Experiment retention, sharing roles and
anonymization still require dedicated design before publication.

## Native invariants at the application boundary

- Preserve stable team UUIDs; never use names or array positions as identity.
- The CLI supports 2–20 teams, even, and 1–80 imported rounds. FDS further
  limits round counts and mapped Serie A days to 34 through 2003/2004 or
  38 from 2004/2005; see [historical bounds](competitions.md#historical-matchday-bounds-g4).
  The native contract, not the database schema alone, determines simulation readiness.
- Store or losslessly convert fantasy scores in integer tenths using Decimal at
  the input boundary. A pending score has placeholder zero; a final zero is valid.
- Keep fixtures directed and matchday scores attached to the original mapped
  Serie A matchday. Never shuffle scores with opponents.
- Keep complete rules or explicitly use native defaults. Record the effective
  configuration; do not silently replace missing fields with guesses.

Refer to [CRD JSON CLI v1](https://github.com/AlessVolpe/CentralRankingDogma/blob/v3.1.4/docs/integration/json-cli-v1.md)
for authoritative bounds, field names and semantics. See also
[ADR 0003](../adr/0003-persistence-strategy.md).
