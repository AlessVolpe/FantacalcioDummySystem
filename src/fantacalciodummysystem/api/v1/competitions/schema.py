# SPDX-License-Identifier: AGPL-3.0-only

"""Explicit OpenAPI operation annotations for the competition transport.

DRF inference alone cannot describe strict JSON types, tagged configuration
unions, the aggregate version headers or canonical snapshot bytes. These
annotations are consumed by spectacular; never hand-edit its generated YAML.
"""

from collections.abc import Callable

from drf_spectacular.utils import extend_schema

from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_PRESET,
    MAX_U32,
)
from fantacalciodummysystem.competitions.snapshot_validation import RankingCriterion
from fantacalciodummysystem.competitions.validators import CompetitionStatus

from ...problems import MEDIA_TYPE
from ..schema import Schema, body, obj, operation, ref
from .concurrency import EXPECTED_HEADER, VERSION_HEADER

UUID: Schema = {
    "type": "string",
    "format": "uuid",
    "pattern": "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
}
BIGINT: Schema = {
    "type": "string",
    "pattern": "^[1-9][0-9]{0,18}$",
    "maxLength": 19,
    "description": "Decimal signed-bigint identifier/version, 1–9223372036854775807.",
}
TEXT: Schema = {"type": "string"}
BOOLEAN: Schema = {"type": "boolean"}
TIMESTAMP: Schema = {"type": "string", "format": "date-time"}
DIGEST: Schema = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
STATUS: Schema = {"type": "string", "enum": list(CompetitionStatus.values)}
COMPATIBILITY: Schema = {
    "type": "string",
    "enum": ["reference_compatible", "unsupported_policy", "unknown_policy"],
}


def uint(maximum: int = MAX_U32, minimum: int = 0) -> Schema:
    return {"type": "integer", "minimum": minimum, "maximum": maximum}


def text(maximum: int, minimum: int = 0) -> Schema:
    return {"type": "string", "minLength": minimum, "maxLength": maximum}


def array(items: Schema, maximum: int, minimum: int = 0) -> Schema:
    return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}


def nullable(schema: Schema) -> Schema:
    return {"anyOf": [schema, {"type": "null"}]}


def optional_object(required: list[str], **properties: Schema) -> Schema:
    return {**obj(**properties), "required": required}


def tagged(value: str) -> Schema:
    return {"type": "string", "const": value}


NAME = text(150, 1)
DESCRIPTION = text(2000)
SEASON = uint(9998, 1988)
TEAM_NAME = {
    **text(255, 1),
    "description": "Trimmed nonempty name, at most 255 UTF-8 bytes.",
}
REASON = text(500)
DAY = uint(38, 1)
SCORE_STATUS: Schema = {"type": "string", "enum": ["FINAL", "PENDING"]}
METADATA_CREATE = optional_object(
    ["name", "season_start_year"],
    name=NAME,
    season_start_year=SEASON,
    description=DESCRIPTION,
)
METADATA_PATCH = {
    **optional_object([], name=NAME, season_start_year=SEASON, description=DESCRIPTION),
    "minProperties": 1,
}
COMPETITION = obj(
    id=UUID,
    name=NAME,
    description=DESCRIPTION,
    season_start_year=SEASON,
    season_label=TEXT,
    status=STATUS,
    source_version=BIGINT,
    score_basis_confirmed=BOOLEAN,
    created_at=TIMESTAMP,
    updated_at=TIMESTAMP,
    archived_at=nullable(TIMESTAMP),
)
TEAM_INPUT = obj(name=TEAM_NAME)
TEAM = obj(id=UUID, name=TEAM_NAME, created_at=TIMESTAMP, updated_at=TIMESTAMP)
FIXTURE_INPUT = obj(home_team_id=UUID, away_team_id=UUID)
ROUND_INPUT = obj(
    league_ordinal=DAY, serie_a_matchday=DAY, fixtures=array(FIXTURE_INPUT, 10, 1)
)
CALENDAR_INPUT = obj(rounds=array(ROUND_INPUT, 38, 1))
FIXTURE = obj(id=BIGINT, home_team_id=UUID, away_team_id=UUID)
ROUND = obj(
    id=BIGINT, league_ordinal=DAY, serie_a_matchday=DAY, fixtures=array(FIXTURE, 10, 1)
)
CALENDAR = obj(source_version=BIGINT, rounds=array(ROUND, 38))
SCORE = obj(
    team_id=UUID, serie_a_matchday=DAY, points_tenths=uint(), status=SCORE_STATUS
)
SCORES_INPUT = obj(scores=array(SCORE, 760, 1))
CORRECTIONS_INPUT = obj(scores=array(SCORE, 760, 1), reason=text(500, 1))
SCORES = obj(source_version=BIGINT, scores=array(SCORE, 760))
BASIS = obj(confirmed=BOOLEAN)
OPTIONAL_REASON = optional_object([], reason=REASON)
REQUIRED_REASON = obj(reason=text(500, 1))
RULE_VALUES = obj(
    goal_thresholds_tenths=array(uint(), 8, 8),
    post_eighth_step_tenths=uint(minimum=1),
    limit_victory_enabled=BOOLEAN,
    limit_victory_max_gap_tenths=uint(),
    limit_victory_include_subthreshold=BOOLEAN,
    limit_draw_enabled=BOOLEAN,
    limit_draw_min_gap_tenths=uint(),
    limit_draw_include_subthreshold=BOOLEAN,
    home_advantage_enabled=BOOLEAN,
    home_advantage_tenths=uint(),
    home_advantage_exclude_final_cycle=BOOLEAN,
)
RULE_INPUT = {
    "oneOf": [
        obj(mode=tagged("custom"), configuration=RULE_VALUES),
        obj(mode=tagged("preset"), preset=tagged(CRD_DEFAULT_PRESET)),
    ]
}
RULE_RECORD = obj(
    format_version={"type": "integer", "const": 1},
    preset={"type": "string", "enum": ["", CRD_DEFAULT_PRESET]},
    configuration=RULE_VALUES,
)
RULES = obj(source_version=BIGINT, rules=nullable(RULE_RECORD))
CRITERIA = {
    **array(
        {"type": "string", "enum": [item.value for item in RankingCriterion]}, 6, 1
    ),
    "uniqueItems": True,
}
POLICY_VALUES = obj(
    win_points=uint(), draw_points=uint(), loss_points=uint(), ranking_criteria=CRITERIA
)
POLICY_INPUT = {
    "oneOf": [
        obj(mode=tagged("custom"), configuration=POLICY_VALUES),
        obj(mode=tagged("native_reference")),
    ]
}
POLICY_RECORD = obj(
    format_version={"type": "integer", "const": 1},
    origin={"type": "string", "enum": ["declared", "native_reference"]},
    configuration=POLICY_VALUES,
)
POLICY = obj(
    source_version=BIGINT,
    policy=nullable(POLICY_RECORD),
    native_compatibility=COMPATIBILITY,
)
VALIDATION = obj(
    source_version=BIGINT,
    issues=array(
        {
            "type": "string",
            "enum": [
                "invalid_calendar",
                "invalid_score_matrix",
                "invalid_rules",
                "unconfirmed_score_basis",
                "score_capacity",
            ],
        },
        5,
    ),
    team_count=uint(20),
    round_count=uint(38),
    expected_scores=uint(760),
    score_count=uint(760),
    final_count=uint(760),
    pending_count=uint(760),
    finalized_prefix_rounds=uint(38),
    valid=BOOLEAN,
    all_final=BOOLEAN,
)
REVISION = obj(
    id=UUID,
    revision_number=BIGINT,
    source_version=BIGINT,
    format_version={"type": "integer", "const": 1},
    content_sha256=DIGEST,
    created_by_id=UUID,
    created_at=TIMESTAMP,
    reason=REASON,
)
IMPORT_EVIDENCE = obj(
    format_version={"type": "integer", "const": 1},
    source_format={
        "type": "string",
        "enum": ["fds-json-v1", "fantacalcio-calendar-xlsx-v1"],
    },
    source_sha256=DIGEST,
    season_start_year=SEASON,
    score_basis_confirmed={"type": "boolean", "const": True},
    result_status_confirmed={"type": "boolean", "const": True},
    team_mapping=array(obj(source_id=text(255, 1), team_uuid=UUID), 20),
    rounds=array(
        obj(
            league_ordinal=DAY,
            serie_a_matchday=DAY,
            fixtures=array(obj(home_uuid=UUID, away_uuid=UUID), 10, 1),
        ),
        38,
    ),
    score_observations=array(
        obj(
            team_uuid=UUID,
            serie_a_matchday=DAY,
            points_tenths=uint(),
            status=SCORE_STATUS,
        ),
        760,
    ),
    reported_results=array(
        obj(
            serie_a_matchday=DAY,
            home_uuid=UUID,
            away_uuid=UUID,
            home_goals=uint(),
            away_goals=uint(),
        ),
        380,
    ),
)
# The immutable FDS snapshot has a separate format version. Describe v1's
# exact structure rather than embedding its native request or ORM records.
SNAPSHOT = obj(
    format_version={"type": "integer", "const": 1},
    competition=obj(
        uuid=UUID, name=NAME, description=DESCRIPTION, season_start_year=SEASON
    ),
    teams=array(obj(uuid=UUID, name=TEAM_NAME), 20, 2),
    rounds=array(
        obj(
            league_ordinal=DAY,
            serie_a_matchday=DAY,
            fixtures=array(obj(home_uuid=UUID, away_uuid=UUID), 10, 1),
        ),
        38,
        1,
    ),
    scores=array(
        obj(
            team_uuid=UUID,
            serie_a_matchday=DAY,
            points_tenths=uint(),
            status=SCORE_STATUS,
        ),
        760,
        2,
    ),
    rules=RULE_RECORD,
    score_basis=tagged("team_intrinsic_confirmed"),
    sporting_policy=nullable(
        obj(
            format_version={"type": "integer", "const": 1},
            origin={"type": "string", "enum": ["declared", "native_reference"]},
            championship_points=obj(win=uint(), draw=uint(), loss=uint()),
            ranking_criteria=CRITERIA,
        )
    ),
    native_reference=obj(
        engine=tagged("CRD"),
        release=tagged("3.1.4"),
        wire_version=tagged("1.0"),
        policy_compatibility=COMPATIBILITY,
    ),
    provenance=obj(
        format_version={"type": "integer", "const": 1},
        imports=array(IMPORT_EVIDENCE, 1),
    ),
)
REVISION_DETAIL = obj(**REVISION["properties"], snapshot=SNAPSHOT)
LIFECYCLE_EVENT = obj(
    id=BIGINT,
    actor_id=UUID,
    from_status=nullable(STATUS),
    to_status=STATUS,
    source_version=BIGINT,
    occurred_at=TIMESTAMP,
    reason=REASON,
)
SCORE_CORRECTION = obj(
    id=BIGINT,
    actor_id=UUID,
    team_id=UUID,
    serie_a_matchday=DAY,
    old_points_tenths=uint(),
    new_points_tenths=uint(),
    new_status=SCORE_STATUS,
    reason=text(500, 1),
    source_version=BIGINT,
    occurred_at=TIMESTAMP,
)


def paginated(item: Schema, *, scoped: bool) -> Schema:
    properties: dict[str, Schema] = {
        "count": {"type": "integer", "minimum": 0},
        "next": nullable({"type": "string", "format": "uri"}),
        "previous": nullable({"type": "string", "format": "uri"}),
        "results": array(item, 100),
    }
    if scoped:
        properties["source_version"] = BIGINT
    return obj(**properties)


def contract(
    name: str,
    summary: str,
    method: str,
    *,
    response: Schema | None = None,
    request: Schema | None = None,
    status: int = 200,
    scoped: bool = True,
    child: str | None = None,
    page: bool = False,
    filters: bool = False,
    optional_body: bool = False,
    created_or_reused: bool = False,
    download: bool = False,
    deleted_parent: bool = False,
    aggregate_body: bool = False,
) -> Schema:
    unsafe = method != "GET"
    errors = [400, 403, 405, 406]
    if scoped:
        errors.append(404)
    if unsafe:
        errors.append(409)
        if request is not None:
            errors.extend([413, 415])
    result = operation(
        name,
        summary,
        status,
        request=request,
        response=response,
        errors=tuple(errors),
        protected=True,
        unsafe=unsafe,
        tag="Competitions",
    )
    parameters: list[Schema] = []
    if scoped:
        parameters.append(
            {"name": "competition_id", "in": "path", "required": True, "schema": UUID}
        )
    if child is not None:
        parameters.append(
            {"name": child, "in": "path", "required": True, "schema": UUID}
        )
    if scoped and unsafe:
        parameters.append(
            {
                "name": EXPECTED_HEADER,
                "in": "header",
                "required": True,
                "schema": BIGINT,
            }
        )
    if page:
        parameters.extend(
            [
                {
                    "name": "page",
                    "in": "query",
                    "required": False,
                    "schema": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 999999999,
                        "default": 1,
                    },
                },
                {
                    "name": "page_size",
                    "in": "query",
                    "required": False,
                    "schema": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 100,
                        "default": 25,
                    },
                },
            ]
        )
        result["responses"].setdefault(
            "404",
            {
                "description": "Problem Details response",
                "content": body(ref("Problem"), MEDIA_TYPE),
            },
        )
    if filters:
        parameters.extend(
            [
                {"name": "status", "in": "query", "required": False, "schema": STATUS},
                {
                    "name": "season_start_year",
                    "in": "query",
                    "required": False,
                    "schema": SEASON,
                },
            ]
        )
    if parameters:
        result["parameters"] = parameters
    if request is not None:
        result["requestBody"]["description"] = "Maximum JSON body: " + (
            "256 KiB." if aggregate_body else "16 KiB."
        )
        if optional_body:
            result["requestBody"]["required"] = False
    success = result["responses"][str(status)]
    headers: dict[str, Schema] = {}
    if not deleted_parent and (scoped or status == 201):
        headers[VERSION_HEADER] = {
            "schema": BIGINT,
            "description": "Current competition source version.",
        }
    if status == 201:
        headers["Location"] = {"schema": {"type": "string", "format": "uri-reference"}}
    if download:
        headers["Content-Disposition"] = {"schema": TEXT}
        headers["X-Content-SHA256"] = {
            "schema": DIGEST,
            "description": "SHA-256 of exact canonical response bytes.",
        }
        success["description"] = (
            "Canonical UTF-8 FDS snapshot bytes; no JSON re-rendering."
        )
    if headers:
        success["headers"] = headers
    if created_or_reused:
        result["responses"]["200"] = {
            **success,
            "description": "Existing same-version revision reused.",
        }
        success["description"] = "New immutable revision created."
    return result


def documented[F: Callable[..., object]](spec: Schema) -> Callable[[F], F]:
    # spectacular attaches an ExtendedSchema to the method, returning the same
    # callable. Keep the application method's type even with untyped imports.
    def decorate(method: F) -> F:
        extend_schema(operation=spec)(method)
        return method

    return decorate
