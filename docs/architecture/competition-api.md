# Competition HTTP resources (0.3.0 PR 5)

The API is a transport over the owner-scoped competition services. See
[competition architecture](competitions.md), [REST conventions](rest-api.md)
and the generated [OpenAPI document](../openapi-v1.yaml). This document
describes PR 5 resources; PR 6 adds the separate
[historical import endpoints](competition-import-v1.md). Both sets are verified
in the [0.3.0 acceptance record](../verification/competition-0.3.0.md).

## Routes

All paths below are relative to `/api/v1/competitions/`. `{competition_id}`,
`{team_id}` and `{revision_id}` are UUIDs. Paths retain trailing slashes.

| Relative resource | Methods | Success |
| --- | --- | --- |
| `/` | GET, POST | 200 list, 201 creation |
| `/{competition_id}/` | GET, PATCH, DELETE | 200, 200, 204 |
| `/{competition_id}/teams/` | GET, POST | 200 list, 201 creation |
| `/{competition_id}/teams/{team_id}/` | GET, PATCH, DELETE | 200, 200, 204 |
| `/{competition_id}/calendar/` | GET, PUT, DELETE | 200, 200, 204 |
| `/{competition_id}/scores/` | GET, PATCH | 200, 200 |
| `/{competition_id}/scores/corrections/` | GET, POST | 200 audit list, 200 corrected matrix |
| `/{competition_id}/score-basis/` | PUT | 200 competition |
| `/{competition_id}/rules/` | GET, PUT | 200, 200 |
| `/{competition_id}/sporting-policy/` | GET, PUT, DELETE | 200, 200, 204 |
| `/{competition_id}/validation/` | GET | 200 report |
| `/{competition_id}/activate/` | POST | 200 competition |
| `/{competition_id}/complete/` | POST | 200 competition |
| `/{competition_id}/reopen/` | POST | 200 competition |
| `/{competition_id}/archive/` | POST | 200 competition |
| `/{competition_id}/lifecycle-events/` | GET | 200 audit list |
| `/{competition_id}/revisions/` | GET, POST | 200 list, 201 new or 200 reused |
| `/{competition_id}/revisions/{revision_id}/` | GET | 200 verified detail |
| `/{competition_id}/revisions/{revision_id}/snapshot/` | GET | 200 canonical JSON download |

The generated schema enumerates all operations, exact path parameters and
request/response projections. No public object access, ownership transfer,
individual fixture mutations, arbitrary score deletes or revision mutations.

## Authentication, concurrency and numbers

Use the existing same-origin cookie session; acquire CSRF from
`GET /api/v1/auth/csrf/` and send `X-CSRFToken` on unsafe requests. DRF session
authentication enforces CSRF on authenticated requests. Unauthenticated
protected requests receive 403 `authentication_required`; CSRF and account
eligibility failures receive 403 `permission_denied`. The domain rechecks
active verified account eligibility and private ownership; staff/superuser
flags do not bypass it. Foreign or absent parent/child IDs return 404 on valid
requests. Authentication and transport validation precede domain writes.

Every unsafe operation on an existing competition requires exactly one
`X-Expected-Source-Version` header containing canonical positive ASCII decimal
text (no signs, whitespace or leading zero, maximum 9223372036854775807).
Invalid/missing values return 400; a valid stale version returns 409
`stale_source_version`. Initial competition creation needs no version header.
The server validates the version inside the existing locked transaction.
Reverse proxies must not silently discard repeated version headers; comma-joined
values are rejected by the application.

Successful scoped responses and competition creation include `X-Source-Version`.
The exception is successful physical deletion of the parent (204): no live
source version remains. Error responses never disclose a version. Aggregate
JSON responses include `source_version`; paginated scoped lists include it at
the envelope level. Team details use the header. Revision list/detail metadata
contains the revision's *captured* source version; the response header is the
current parent version. No source version changes on equivalent no-op writes
or on revision freezing. Use the returned version for the next mutation.

UUIDs are canonical lowercase hyphenated strings. Bigint IDs, source versions
and revision numbers in the HTTP projection are decimal strings, so browser
clients never lose precision. UInt32 scores, thresholds, matchdays, counts,
season years and format versions remain JSON integers. This projection does
not change immutable FDS snapshot v1 or the native wire format.

## JSON input and resource budgets

Request objects reject unknown and read-only fields, incorrect JSON types,
implicit numeric/string/bool coercion, null for nonnullable fields, invalid
Unicode and embedded NUL in text. Integer fields require actual JSON integer
tokens; a fraction or exponent representation is not accepted. Domain services
remain authoritative for cross-record rules, lifecycle, historical bounds and
score capacity. Metadata PATCH requires at least one editable field and merges
under the aggregate lock. DELETE operations accept no request body. Optional
reason actions accept an absent body or an object containing an optional reason;
reopening and score corrections require a nonempty reason.

Ordinary JSON requests retain the inclusive 16 KiB limit. Only calendar PUT,
scores PATCH and score-correction POST use the inclusive 256 KiB limit. Reuse
UTF-8 decoding, duplicate-member rejection (including escaped aliases),
nonfinite and float-overflow rejection from the existing `StrictJSONParser`.
The parser does not perform numerical domain validation. No new dependency.

Container microbenchmark (CPython 3.13.5, Linux x86-64, synthetic compact JSON,
median of five repeated batches; no Django, serialization or database overhead):

| Parser | 64 B metadata (us) | 43,960 B calendar (us) | 83,432 B scores (us) |
| --- | ---: | ---: | ---: |
| Standard json | 1.24 | 113.57 | 346.84 |
| Existing strict json | 2.36 | 191.61 | 563.50 |
| Strict dict-length duplicate hook | 2.47 | 205.74 | 527.40 |
| orjson 3.11.9 | 0.29 | 61.01 | 174.55 |
| ujson 5.12.1 | 0.31 | 100.29 | 264.85 |
| Strict validation then orjson | 2.85 | 260.15 | 694.44 |

Standard json, orjson and ujson accepted repeated keys in this benchmark;
standard json and ujson also accepted tested nonfinite inputs. All strict
variants rejected duplicate keys, escaped duplicate keys, invalid UTF-8,
NaN and float overflow. The alternate hook is not consistently faster across
payloads; double parsing removes the fast parser's advantage. Keep the existing
verified single-pass implementation. These local measurements are evidence for
the choice, not a portable performance guarantee or CI timing gate.

## Examples

Create a draft with `POST /api/v1/competitions/`:

```json
{"name":"Historical league","season_start_year":2026,"description":""}
```

Register each team with `POST /{competition_id}/teams/` and `{"name":"Team A"}`.
Use the returned UUIDs, not names, for fixture or observation identity. Replace
the whole calendar with `PUT /{competition_id}/calendar/`:

```json
{"rounds":[{"league_ordinal":1,"serie_a_matchday":4,"fixtures":[{"home_team_id":"00000000-0000-0000-0000-000000000001","away_team_id":"00000000-0000-0000-0000-000000000002"}]}]}
```

Update independent score cells with `PATCH /{competition_id}/scores/`:

```json
{"scores":[{"team_id":"00000000-0000-0000-0000-000000000001","serie_a_matchday":4,"points_tenths":665,"status":"FINAL"}]}
```

Explicit correction uses the same score array plus `reason` at
`POST /{competition_id}/scores/corrections/`. The domain rejects ordinary
changes to finalized scores and records historical corrections atomically.

Match-rule PUT uses `{"mode":"preset","preset":"crd-default-v3.1.4"}` or
`{"mode":"custom","configuration":{...}}` with all eleven fields specified.
The literal ellipsis is illustrative, not accepted JSON. GET returns
`{"source_version":"7","rules":null}` if no rule configuration exists;
otherwise the nested rules record includes format version, preset and all
values. Presets are explicit selections, never inferred.

Sporting-policy PUT uses `{"mode":"native_reference"}` or, for example:

```json
{"mode":"custom","configuration":{"win_points":3,"draw_points":1,"loss_points":0,"ranking_criteria":["championship_points","fantasy_total","goal_difference","head_to_head"]}}
```

An unknown policy returns `policy: null` and `native_compatibility:
"unknown_policy"`. Clearing the policy restores this unknown state. The
static classification concerns the declared sporting policy, not native
execution feasibility. Score-basis PUT accepts `{"confirmed":true}`.

## Read consistency, pagination and revisions

Competition, team, lifecycle event, score-correction and revision listings
use the existing page-number paginator (default 25, maximum 100). Only the
competition list accepts extra exact `status` and `season_start_year` filters;
all states are included by default. Reject unknown or repeated list parameters.
Order competitions by creation descending and UUID, teams by creation ascending
and UUID, revisions by revision number descending, lifecycle events by source
version descending, corrections by source version descending then mapped day
and team UUID. Complete bounded calendars and scores are not paginated.

Multi-query scoped reads and partial metadata merging use the shared account-
first competition lock. Materialize response data under that lock; returned
immutable domain projections already carry their own source version. List
pagination is not a cross-request snapshot guarantee. The domain validates
and commits mutations atomically; the HTTP layer does not write models.

Freeze POST returns 201 with Location when a revision is created, or 200 with
the original metadata and Location when the same source version is reused.
The creation/reuse flag is determined inside the domain transaction. Revision
lists never load snapshot content. Detail and canonical download both verify
revision integrity before returning the content. The download serves exact
canonical UTF-8 bytes with `Content-Type: application/json`, a safe attachment
filename and `X-Content-SHA256`. Re-rendering a detail response as JSON is not
an equivalent canonical export. Archived revisions remain private and readable.

## Errors and generated contract

Map domain invalid input to 400 `validation_error`, access denial to 403,
missing/foreign resources to 404 and conflicts to 409, including the distinct
stale-source code. Invalid JSON, unsupported content, oversize requests and
content negotiation retain existing parser/media behavior. Revision integrity
failures are server errors; let Django log and sanitize them rather than
exposing exception messages or historical data. All responses are no-store.
The validation resource exposes stable issue identifiers without returning
internal exception strings. Preserve existing authentication and health APIs.

The DRF views have explicit operation annotations for strict input shapes,
nullable configurations, tagged unions, canonical snapshot v1, header fields,
pagination and Problem Details. Run spectacular against the locked environment
and commit its generated YAML; do not hand-edit the generated file.

```sh
uv run --locked python manage.py spectacular --settings=fantacalciodummysystem.config.settings.static --validate --fail-on-warn --file docs/openapi-v1.yaml
uv run --locked python -m scripts.check_openapi
```

Run both strict type checkers, database-free HTTP/serializer/parser contract
checks and guarded PostgreSQL tests, including maximum-sized aggregate writes,
private ownership, real session CSRF, revision idempotency, exact download bytes,
audit reads and concurrent freeze requests. Imports and native execution remain
out of scope.
