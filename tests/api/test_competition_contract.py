# SPDX-License-Identifier: AGPL-3.0-only

"""Database-free checks of the competition HTTP contract and strict transport."""

import json
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from django.test import Client, override_settings
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from fantacalciodummysystem.api.parsers import (
    MAX_AGGREGATE_BODY,
    MAX_BODY,
    AggregateJSONParser,
    BodyTooLarge,
    StrictJSONParser,
)
from fantacalciodummysystem.api.problems import MEDIA_TYPE
from fantacalciodummysystem.api.v1.competitions import serializers as inp
from fantacalciodummysystem.api.v1.competitions.concurrency import expected_version
from fantacalciodummysystem.competitions.scoring_validation import CRD_DEFAULT_PRESET

BASE = "/api/v1/competitions/"
COMPETITION = str(UUID(int=1))
TEAM = str(UUID(int=2))
REVISION = str(UUID(int=3))


@pytest.mark.parametrize(
    "bad", [{"source_version": "3"}, {"name": "x", "owner_id": TEAM}, [], "x", None]
)
def test_object_rejection_raises_serializable_validation_error(bad: object) -> None:
    serializer = inp.MetadataPatchSerializer(data=bad)
    with pytest.raises(ValidationError) as exc:
        serializer.is_valid(raise_exception=True)
    assert "non_field_errors" in serializer.errors
    assert isinstance(exc.value.detail, dict)
    assert "non_field_errors" in exc.value.detail


def test_nested_object_rejection_raises_validation_error() -> None:
    serializer = inp.CalendarInputSerializer(
        data={
            "rounds": [
                {
                    "league_ordinal": 1,
                    "serie_a_matchday": 4,
                    "fixtures": [
                        {"home_team_id": TEAM, "away_team_id": COMPETITION, "id": "1"}
                    ],
                }
            ]
        }
    )
    with pytest.raises(ValidationError) as exc:
        serializer.is_valid(raise_exception=True)
    assert isinstance(exc.value.detail, dict)
    assert "rounds" in exc.value.detail


# Independent expected inventory: fail if any new operation is undocumented or
# if a schema operation cannot be reached at its declared route.
OPERATIONS: dict[str, tuple[str, ...]] = {
    "": ("get", "post"),
    "{competition_id}/": ("get", "patch", "delete"),
    "{competition_id}/teams/": ("get", "post"),
    "{competition_id}/teams/{team_id}/": ("get", "patch", "delete"),
    "{competition_id}/calendar/": ("get", "put", "delete"),
    "{competition_id}/scores/": ("get", "patch"),
    "{competition_id}/scores/corrections/": ("get", "post"),
    "{competition_id}/score-basis/": ("put",),
    "{competition_id}/rules/": ("get", "put"),
    "{competition_id}/sporting-policy/": ("get", "put", "delete"),
    "{competition_id}/validation/": ("get",),
    "{competition_id}/activate/": ("post",),
    "{competition_id}/complete/": ("post",),
    "{competition_id}/reopen/": ("post",),
    "{competition_id}/archive/": ("post",),
    "{competition_id}/lifecycle-events/": ("get",),
    "{competition_id}/revisions/": ("get", "post"),
    "{competition_id}/revisions/{revision_id}/": ("get",),
    "{competition_id}/revisions/{revision_id}/snapshot/": ("get",),
    "{competition_id}/imports/preview/": ("post",),
    "{competition_id}/imports/apply/": ("post",),
    "{competition_id}/imports/": ("get",),
    "{competition_id}/imports/{import_id}/": ("get",),
}


def test_all_competition_operations_require_authentication_and_match_schema() -> None:
    browser = Client(enforce_csrf_checks=True)
    with override_settings(FDS_API_DOCS_ENABLED=True):
        response = browser.get(
            "/api/v1/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
    assert response.status_code == 200
    paths = response.json()["paths"]
    actual = {
        (route.removeprefix(BASE), method)
        for route, operations in paths.items()
        if route.startswith(BASE)
        for method in operations
        if method in {"get", "post", "patch", "put", "delete", "head", "options"}
    }
    assert actual == {
        (route, method) for route, methods in OPERATIONS.items() for method in methods
    }
    for route, methods in OPERATIONS.items():
        for method in methods:
            contract = paths[BASE + route][method]
            security: dict[str, list[str]] = {"cookieAuth": []}
            if method != "get":
                csrf_scopes: list[str] = []
                security["csrfToken"] = csrf_scopes
            assert contract["security"] == [security]
            parameters = contract.get("parameters", [])
            version_required = bool(route) and method != "get"
            assert (
                any(
                    p["name"] == "X-Expected-Source-Version" and p["required"]
                    for p in parameters
                )
                == version_required
            )
            assert MEDIA_TYPE in contract["responses"]["403"]["content"]
            path = BASE + route.format(
                competition_id=COMPETITION,
                team_id=TEAM,
                revision_id=REVISION,
                import_id=REVISION,
            )
            result = browser.generic(
                method.upper(),
                path,
                data=b"" if method in ("get", "delete") else b"{}",
                content_type="application/json",
            )
            assert result.status_code == 403, (path, method, result.status_code)
            assert result.json()["code"] == "authentication_required"
            assert result["Content-Type"] == MEDIA_TYPE
            assert result["Cache-Control"] == "no-store"
    freeze = paths[BASE + "{competition_id}/revisions/"]["post"]
    assert {"200", "201"} <= set(freeze["responses"])
    assert "Location" in freeze["responses"]["201"]["headers"]
    assert "X-Source-Version" in freeze["responses"]["200"]["headers"]
    download = paths[BASE + "{competition_id}/revisions/{revision_id}/snapshot/"]["get"]
    assert "X-Content-SHA256" in download["responses"]["200"]["headers"]
    assert browser.get(BASE + COMPETITION).status_code == 404


@pytest.mark.parametrize(
    "value",
    [
        "",
        "0",
        "01",
        "-1",
        "+1",
        "1.0",
        "1,2",
        " 1",
        "١",
        "9223372036854775808",
        "9" * 100,
    ],
)
def test_expected_version_rejects_noncanonical_header(value: str) -> None:
    request = Request(
        APIRequestFactory().patch("/", HTTP_X_EXPECTED_SOURCE_VERSION=value)
    )
    with pytest.raises(ValidationError):
        expected_version(request)


def test_expected_version_exact_bigint() -> None:
    request = Request(
        APIRequestFactory().patch(
            "/", HTTP_X_EXPECTED_SOURCE_VERSION="9223372036854775807"
        )
    )
    assert expected_version(request) == 2**63 - 1
    with pytest.raises(ValidationError):
        expected_version(Request(APIRequestFactory().patch("/")))


@pytest.mark.parametrize(
    "parser,maximum",
    [(StrictJSONParser, MAX_BODY), (AggregateJSONParser, MAX_AGGREGATE_BODY)],
)
def test_parser_limits_inclusive(parser: type[StrictJSONParser], maximum: int) -> None:
    payload = b"{}" + b" " * (maximum - 2)
    assert parser().parse(BytesIO(payload)) == {}
    with pytest.raises(BodyTooLarge):
        parser().parse(BytesIO(payload + b" "))


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":1,"a":2}',
        b'{"a":1,"\\u0061":2}',
        b'{"a":NaN}',
        b'{"a":1e999}',
        b'{"a":"\xff"}',
        b'{"a": [}',
    ],
)
def test_aggregate_parser_rejects_ambiguous_or_malformed_json(raw: bytes) -> None:
    with pytest.raises(ParseError):
        AggregateJSONParser().parse(BytesIO(raw))


def test_maximum_synthetic_batch_parsing() -> None:
    ids = [str(UUID(int=i + 1)) for i in range(20)]
    pairs = [
        {"home_team_id": ids[i], "away_team_id": ids[i + 1]} for i in range(0, 20, 2)
    ]
    calendar: dict[str, Any] = {
        "rounds": [
            {"league_ordinal": day, "serie_a_matchday": day, "fixtures": pairs}
            for day in range(1, 39)
        ]
    }
    scores: dict[str, Any] = {
        "scores": [
            {
                "team_id": team,
                "serie_a_matchday": day,
                "points_tenths": 665,
                "status": "FINAL",
            }
            for day in range(1, 39)
            for team in ids
        ]
    }
    for payload, serializer_class in (
        (calendar, inp.CalendarInputSerializer),
        (scores, inp.ScoresInputSerializer),
    ):
        raw = json.dumps(payload).encode("utf-8")
        assert MAX_BODY < len(raw) < MAX_AGGREGATE_BODY
        with pytest.raises(BodyTooLarge):
            StrictJSONParser().parse(BytesIO(raw))
        parsed = AggregateJSONParser().parse(BytesIO(raw))
        assert parsed == payload
        serializer = serializer_class(data=parsed)
        assert serializer.is_valid(), serializer.errors
    assert len(inp.round_inputs(calendar_from_json(calendar))) == 38
    serializer = inp.ScoresInputSerializer(data=scores)
    assert serializer.is_valid()
    assert len(inp.score_inputs(serializer.validated_data)) == 760


def test_nested_array_limits_and_types() -> None:
    fixture: dict[str, object] = {"home_team_id": TEAM, "away_team_id": COMPETITION}
    round_row: dict[str, object] = {
        "league_ordinal": 1,
        "serie_a_matchday": 4,
        "fixtures": [fixture],
    }
    score: dict[str, object] = {
        "team_id": TEAM,
        "serie_a_matchday": 4,
        "points_tenths": 665,
        "status": "FINAL",
    }
    empty: list[object] = []
    null_row: list[object] = [None]
    fixture_inputs: tuple[object, ...] = (
        empty,
        [fixture] * 11,
        {"0": fixture},
        null_row,
    )
    for value in fixture_inputs:
        assert not inp.RoundInputSerializer(
            data={**round_row, "fixtures": value}
        ).is_valid()
    round_inputs: tuple[object, ...] = (
        empty,
        [round_row] * 39,
        {"0": round_row},
        null_row,
    )
    for value in round_inputs:
        assert not inp.CalendarInputSerializer(data={"rounds": value}).is_valid()
    score_inputs: tuple[object, ...] = (empty, [score] * 761, {"0": score}, null_row)
    for value in score_inputs:
        assert not inp.ScoresInputSerializer(data={"scores": value}).is_valid()


def calendar_from_json(data: dict[str, Any]) -> dict[str, Any]:
    serializer = inp.CalendarInputSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


@pytest.mark.parametrize("bad", [True, False, 6.0, "6", None, -1, 2**32])
def test_score_input_rejects_coercion_and_range_errors(bad: object) -> None:
    serializer = inp.ScoreInputSerializer(
        data={
            "team_id": TEAM,
            "serie_a_matchday": 4,
            "points_tenths": bad,
            "status": "FINAL",
        }
    )
    assert not serializer.is_valid()


@pytest.mark.parametrize("bad", ["true", 1, 0, None, [], {}])
def test_basis_requires_actual_boolean(bad: object) -> None:
    assert not inp.ScoreBasisSerializer(data={"confirmed": bad}).is_valid()


@pytest.mark.parametrize("bad", [1, True, None, "", "  ", "x\x00", "\ud800"])
def test_team_rejects_invalid_name_types_and_unicode(bad: object) -> None:
    assert not inp.TeamInputSerializer(data={"name": bad}).is_valid()


@pytest.mark.parametrize("bad", [1, True, None, TEAM.replace("-", ""), "not-a-uuid"])
def test_uuid_requires_canonical_string(bad: object) -> None:
    assert not inp.FixtureInputSerializer(
        data={"home_team_id": bad, "away_team_id": TEAM}
    ).is_valid()


@pytest.mark.parametrize(
    "bad", [{"name": "x", "owner_id": TEAM}, {"status": "active"}, {}, [], None]
)
def test_metadata_patch_rejects_mass_assignment_and_empty_patch(bad: object) -> None:
    assert not inp.MetadataPatchSerializer(data=bad).is_valid()


def test_strict_nested_and_tagged_configurations() -> None:
    assert inp.RulesInputSerializer(
        data={"mode": "preset", "preset": CRD_DEFAULT_PRESET}
    ).is_valid()
    assert not inp.RulesInputSerializer(
        data={"mode": "preset", "preset": CRD_DEFAULT_PRESET, "configuration": {}}
    ).is_valid()
    assert not inp.RulesInputSerializer(data={"mode": "custom"}).is_valid()
    assert inp.PolicyInputSerializer(data={"mode": "native_reference"}).is_valid()
    assert not inp.PolicyInputSerializer(
        data={"mode": "native_reference", "configuration": None}
    ).is_valid()
    assert not inp.CalendarInputSerializer(
        data={
            "rounds": [
                {
                    "league_ordinal": 1,
                    "serie_a_matchday": 4,
                    "fixtures": [
                        {"home_team_id": TEAM, "away_team_id": COMPETITION, "id": "1"}
                    ],
                }
            ]
        }
    ).is_valid()
