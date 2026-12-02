# SPDX-License-Identifier: AGPL-3.0-only

"""Import HTTP schemas. Source documents and frozen snapshots are separate."""

from ..schema import Schema, obj
from . import schema as doc

FORMAT: Schema = {
    "type": "string",
    "enum": ["fds-json-v1", "fantacalcio-calendar-xlsx-v1"],
}
SOURCE_ID = doc.text(255, 1)
MAPPING = {
    "type": "object",
    "additionalProperties": doc.nullable(doc.UUID),
    "minProperties": 2,
    "maxProperties": 20,
    "description": "Exact source IDs mapped to existing UUIDs or null for explicit creation.",
}
PREVIEW_METADATA = doc.optional_object(["format"], format=FORMAT, mapping=MAPPING)
APPLY_METADATA = doc.optional_object(
    [
        "format",
        "mapping",
        "preview_token",
        "confirm_score_basis",
        "confirm_result_status",
    ],
    format=FORMAT,
    mapping=MAPPING,
    preview_token=doc.text(2048, 1),
    confirm_score_basis=doc.BOOLEAN,
    confirm_result_status=doc.BOOLEAN,
    confirm_corrections=doc.BOOLEAN,
    correction_reason=doc.REASON,
    confirm_season_change=doc.BOOLEAN,
)
SUGGESTION = obj(
    source_id=SOURCE_ID, name=doc.TEAM_NAME, exact_matches=doc.array(doc.UUID, 20)
)
CORRECTION = obj(
    team_id=doc.UUID,
    serie_a_matchday=doc.DAY,
    old_points_tenths=doc.uint(),
    old_status=doc.SCORE_STATUS,
    new_points_tenths=doc.uint(),
    new_status=doc.SCORE_STATUS,
)
PLAN = obj(
    new_teams=doc.uint(20),
    added_rounds=doc.uint(38),
    removed_rounds=doc.uint(38),
    remapped_rounds=doc.uint(38),
    added_fixtures=doc.uint(380),
    removed_fixtures=doc.uint(380),
    newly_final=doc.uint(760),
    season_changed=doc.BOOLEAN,
    rules_changed=doc.BOOLEAN,
    policy_changed=doc.BOOLEAN,
    score_basis_changed=doc.BOOLEAN,
    native_compatibility=doc.COMPATIBILITY,
    corrections=doc.array(CORRECTION, 760),
)
PREVIEW = obj(
    source_version=doc.BIGINT,
    source_format=FORMAT,
    source_sha256=doc.DIGEST,
    season_start_year=doc.SEASON,
    team_count=doc.uint(20),
    round_count=doc.uint(38),
    final_count=doc.uint(760),
    pending_count=doc.uint(760),
    reported_result_count=doc.uint(380),
    suggestions=doc.array(SUGGESTION, 20),
    plan=doc.nullable(PLAN),
    preview_token=doc.nullable(doc.text(2048, 1)),
)
RECORD = obj(
    id=doc.UUID,
    source_version=doc.BIGINT,
    source_format=FORMAT,
    source_sha256=doc.DIGEST,
    created_by_id=doc.UUID,
    created_at=doc.TIMESTAMP,
)
DETAIL = obj(**RECORD["properties"], evidence=doc.IMPORT_EVIDENCE)
APPLIED = obj(source_version=doc.BIGINT, created=doc.BOOLEAN, record=RECORD)


def upload_contract(
    name: str,
    summary: str,
    metadata: Schema,
    response: Schema,
    *,
    applying: bool = False,
) -> Schema:
    spec = doc.contract(name, summary, "POST", request=metadata, response=response)
    spec["requestBody"] = {
        "required": True,
        "description": "Exactly one file and one UTF-8 JSON metadata field. Entire multipart request at most 2 MiB.",
        "content": {
            "multipart/form-data": {
                "schema": obj(
                    file={"type": "string", "format": "binary"},
                    metadata={
                        "type": "string",
                        "description": "JSON object encoded as a form field.",
                        "contentMediaType": "application/json",
                        "contentSchema": metadata,
                    },
                )
            }
        },
    }
    if applying:
        spec["responses"]["201"] = {
            **spec["responses"]["200"],
            "description": "New effective import recorded.",
            "headers": {
                **spec["responses"]["200"]["headers"],
                "Location": {"schema": {"type": "string", "format": "uri-reference"}},
            },
        }
    return spec
