# SPDX-License-Identifier: AGPL-3.0-only

"""Consolidated authorization and independent historical reconstruction."""

import hashlib
import json
from typing import Any
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test.client import encode_multipart

from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionImport,
    CompetitionRevision,
    ScoreCorrection,
)
from fantacalciodummysystem.competitions.scoring_validation import CRD_DEFAULT_PRESET
from tests.api.test_competition_contract import OPERATIONS
from tests.competitions.test_historical_import_formats import workbook_bytes
from tests.integration.test_competition_api import (
    BASE,
    Browser,
    League,
    assert_problem,
    decoded,
)
from tests.integration.test_historical_import_api import _source

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


def _multipart(raw: bytes, metadata: dict[str, Any]) -> bytes:
    return encode_multipart(
        "fds-synthetic-boundary",
        {
            "file": SimpleUploadedFile("synthetic.source", raw),
            "metadata": json.dumps(metadata),
        },
    )


MULTIPART = "multipart/form-data; boundary=fds-synthetic-boundary"


def _apply(
    league: League, raw: bytes, kind: str, mapping: dict[str, str | None]
) -> dict[str, Any]:
    metadata = {"format": kind, "mapping": mapping}
    response = league.browser.send(
        "POST",
        league.path + "imports/preview/",
        _multipart(raw, metadata),
        version=league.version,
        content_type=MULTIPART,
    )
    assert response.status_code == 200, response.content
    assert response["X-Source-Version"] == league.version
    result = league.browser.send(
        "POST",
        league.path + "imports/apply/",
        _multipart(
            raw,
            {
                **metadata,
                "preview_token": decoded(response)["preview_token"],
                "confirm_score_basis": True,
                "confirm_result_status": True,
            },
        ),
        version=league.version,
        content_type=MULTIPART,
    )
    assert result.status_code == 201, result.content
    assert int(result["X-Source-Version"]) == int(league.version) + 1
    league.version = result["X-Source-Version"]
    return decoded(result)


def _freeze(league: League) -> tuple[str, bytes, dict[str, Any]]:
    response = league.write("POST", "revisions/", {}, status=201)
    record = decoded(response)
    path = f"revisions/{record['id']}/"
    snapshot = league.read(path)["snapshot"]
    download = league.browser.send("GET", league.path + path + "snapshot/")
    assert download.status_code == 200, download.content
    assert hashlib.sha256(download.content).hexdigest() == record["content_sha256"]
    assert download["X-Content-SHA256"] == record["content_sha256"]
    return path, download.content, snapshot


def _sporting_inputs(snapshot: dict[str, Any]) -> dict[str, object]:
    # Compare independently assigned UUIDs via unique synthetic team names.
    # Preserve fixture direction, round mappings, score status and exact values.
    names = {row["uuid"]: row["name"] for row in snapshot["teams"]}
    assert len(set(names.values())) == len(names)
    return {
        "season": snapshot["competition"]["season_start_year"],
        "teams": sorted(names.values()),
        "rounds": [
            (
                row["league_ordinal"],
                row["serie_a_matchday"],
                sorted(
                    (names[pair["home_uuid"]], names[pair["away_uuid"]])
                    for pair in row["fixtures"]
                ),
            )
            for row in snapshot["rounds"]
        ],
        "scores": sorted(
            (
                names[row["team_uuid"]],
                row["serie_a_matchday"],
                row["points_tenths"],
                row["status"],
            )
            for row in snapshot["scores"]
        ),
        "rules": snapshot["rules"],
        "sporting_policy": snapshot["sporting_policy"],
        "score_basis": snapshot["score_basis"],
        "native_reference": snapshot["native_reference"],
    }


def _configure_rules(league: League) -> None:
    league.write("PUT", "rules/", {"mode": "preset", "preset": CRD_DEFAULT_PRESET})
    league.write("PUT", "sporting-policy/", {"mode": "native_reference"})


def test_full_xlsx_reconstruction_matches_independent_manual_entry() -> None:
    imported = League()
    names = [f"Synthetic {index}" for index in range(1, 11)]
    kind = "fantacalcio-calendar-xlsx-v1"
    _apply(imported, workbook_bytes(10, 35, 8), kind, {name: None for name in names})
    _configure_rules(imported)
    assert imported.read("validation/")["valid"]
    imported.write("POST", "activate/", {})
    old_path, old_bytes, old_snapshot = _freeze(imported)
    assert len(old_snapshot["provenance"]["imports"]) == 1
    rows = imported.read("teams/?page_size=20")["results"]
    mapping: dict[str, str | None] = {row["name"]: row["id"] for row in rows}
    assert set(mapping) == set(names)
    _apply(imported, workbook_bytes(10, 35, 35), kind, mapping)
    assert imported.read("validation/")["all_final"]
    assert imported.read("imports/")["count"] == 2
    imported.write("POST", "complete/", {})
    final_path, final_bytes, imported_snapshot = _freeze(imported)
    assert len(imported_snapshot["provenance"]["imports"]) == 1
    assert len(imported_snapshot["provenance"]["imports"][0]["reported_results"]) == 175
    assert imported_snapshot["provenance"] != old_snapshot["provenance"]

    # Construct expected values from the fixture's documented schedule, NOT
    # from the parser, imported candidate, database or downloaded snapshot.
    manual = League(imported.browser)
    ids = {name: manual.team(name) for name in names}
    rounds: list[dict[str, object]] = []
    observations: list[dict[str, object]] = []
    for ordinal in range(1, 36):
        day = ordinal + 3
        fixtures: list[dict[str, str]] = []
        for index in range(5):
            home, away = names[index], names[index + 5]
            if ordinal % 2 == 0:
                home, away = away, home
            fixtures.append({"home_team_id": ids[home], "away_team_id": ids[away]})
            for name, points in ((home, 665), (away, 700)):
                observations.append(
                    {
                        "team_id": ids[name],
                        "serie_a_matchday": day,
                        "points_tenths": points,
                        "status": "FINAL",
                    }
                )
        rounds.append(
            {"league_ordinal": ordinal, "serie_a_matchday": day, "fixtures": fixtures}
        )
    manual.write("PUT", "calendar/", {"rounds": rounds})
    _configure_rules(manual)
    manual.write("PUT", "score-basis/", {"confirmed": True})
    manual.write("POST", "activate/", {})
    manual.write("PATCH", "scores/", {"scores": observations})
    manual.write("POST", "complete/", {})
    _, _, manual_snapshot = _freeze(manual)
    assert manual_snapshot["provenance"]["imports"] == []
    assert _sporting_inputs(imported_snapshot) == _sporting_inputs(manual_snapshot)
    assert len(imported_snapshot["scores"]) == 350
    assert not ScoreCorrection.objects.exists()

    imported.write("POST", "archive/", {})
    assert imported.read()["status"] == "archived"
    for path, content in ((old_path, old_bytes), (final_path, final_bytes)):
        result = imported.browser.send("GET", imported.path + path + "snapshot/")
        assert result.status_code == 200
        assert result.content == content
    assert b"synthetic-fixture" not in final_bytes


def _mutation_payloads(a: str, b: str) -> dict[tuple[str, str], object]:
    score = {
        "team_id": a,
        "serie_a_matchday": 4,
        "points_tenths": 666,
        "status": "FINAL",
    }
    return {
        ("patch", "{competition_id}/"): {"name": "Forbidden change"},
        ("post", "{competition_id}/teams/"): {"name": "Forbidden team"},
        ("patch", "{competition_id}/teams/{team_id}/"): {"name": "Forbidden rename"},
        ("put", "{competition_id}/calendar/"): {
            "rounds": [
                {
                    "league_ordinal": 1,
                    "serie_a_matchday": 4,
                    "fixtures": [{"home_team_id": a, "away_team_id": b}],
                }
            ]
        },
        ("patch", "{competition_id}/scores/"): {"scores": [score]},
        ("post", "{competition_id}/scores/corrections/"): {
            "scores": [score],
            "reason": "Forbidden correction",
        },
        ("put", "{competition_id}/score-basis/"): {"confirmed": True},
        ("put", "{competition_id}/rules/"): {
            "mode": "preset",
            "preset": CRD_DEFAULT_PRESET,
        },
        ("put", "{competition_id}/sporting-policy/"): {"mode": "native_reference"},
        ("post", "{competition_id}/activate/"): {},
        ("post", "{competition_id}/complete/"): {},
        ("post", "{competition_id}/reopen/"): {"reason": "Forbidden reopening"},
        ("post", "{competition_id}/archive/"): {},
        ("post", "{competition_id}/revisions/"): {},
    }


@pytest.mark.parametrize("staff", [False, True])
def test_every_scoped_operation_rejects_foreign_owner_and_missing_csrf(
    staff: bool,
) -> None:
    league = League()
    raw = _source()
    record = _apply(league, raw, "fds-json-v1", {"a": None, "b": None})["record"]
    teams = league.read("teams/")["results"]
    a, b = (str(row["id"]) for row in teams)
    revision_path, _, _ = _freeze(league)
    revision_id = revision_path.split("/")[1]
    foreign = League(Browser(staff=staff))
    metadata = {"format": "fds-json-v1", "mapping": {"a": a, "b": b}}
    payloads = _mutation_payloads(a, b)
    before = Competition.objects.get(pk=league.id).source_version
    for template, methods in OPERATIONS.items():
        if not template:
            continue  # collection is separately covered by ownership tests
        suffix = template.format(
            competition_id=league.id,
            team_id=a,
            revision_id=revision_id,
            import_id=record["id"],
        )
        for method in methods:
            content_type = "application/json"
            if "imports/preview/" in template or "imports/apply/" in template:
                payload: object = _multipart(
                    raw,
                    {
                        **metadata,
                        "preview_token": "invalid",
                        "confirm_score_basis": True,
                        "confirm_result_status": True,
                    }
                    if "imports/apply/" in template
                    else metadata,
                )
                content_type = MULTIPART
            elif method in ("get", "delete"):
                payload = None
            else:
                payload = payloads[(method, template)]
            assert_problem(
                foreign.browser.send(
                    method.upper(),
                    BASE + suffix,
                    payload,
                    version=league.version,
                    content_type=content_type,
                ),
                404,
                "not_found",
            )
            if method != "get":
                assert_problem(
                    league.browser.send(
                        method.upper(),
                        BASE + suffix,
                        payload,
                        version=league.version,
                        csrf=False,
                        content_type=content_type,
                    ),
                    403,
                    "permission_denied",
                )
    for path in (
        f"teams/{a}/",
        revision_path,
        revision_path + "snapshot/",
        f"imports/{record['id']}/",
    ):
        assert_problem(
            foreign.browser.send("GET", foreign.path + path), 404, "not_found"
        )
    assert_problem(
        league.browser.send("GET", league.path + f"imports/{uuid4()}/"),
        404,
        "not_found",
    )
    assert Competition.objects.get(pk=league.id).source_version == before
    assert CompetitionImport.objects.filter(competition_id=league.id).count() == 1
    assert CompetitionRevision.objects.filter(competition_id=league.id).count() == 1
    assert not ScoreCorrection.objects.exists()


def test_manual_correction_filters_evidence_without_rewriting_history() -> None:
    league = League()
    imported = _apply(league, _source(), "fds-json-v1", {"a": None, "b": None})
    before_path, before_bytes, before = _freeze(league)
    record = imported["record"]
    evidence = league.read(f"imports/{record['id']}/")["evidence"]
    a = next(row["uuid"] for row in before["teams"] if row["name"] == "Synthetic A")
    league.write(
        "POST",
        "scores/corrections/",
        {
            "scores": [
                {
                    "team_id": a,
                    "serie_a_matchday": 4,
                    "points_tenths": 670,
                    "status": "FINAL",
                }
            ],
            "reason": "Synthetic correction",
        },
    )
    _, _, after = _freeze(league)
    projected = after["provenance"]["imports"][0]
    assert len(projected["score_observations"]) == 3
    assert not any(
        row["team_uuid"] == a and row["serie_a_matchday"] == 4
        for row in projected["score_observations"]
    )
    assert projected["reported_results"] == []
    assert projected["rounds"] == evidence["rounds"]
    assert league.read(f"imports/{record['id']}/")["evidence"] == evidence
    retained = league.browser.send("GET", league.path + before_path + "snapshot/")
    assert retained.status_code == 200 and retained.content == before_bytes


def test_invalid_xlsx_is_a_private_validation_error() -> None:
    from tests.competitions.test_historical_import_formats import replace_member

    league = League()
    invalid = b'<?xml version="1.0" encoding="invalid-fds-encoding"?><worksheet/>'
    raw = replace_member(workbook_bytes(2, 1, 1), "xl/worksheets/sheet1.xml", invalid)
    response = league.browser.send(
        "POST",
        league.path + "imports/preview/",
        _multipart(raw, {"format": "fantacalcio-calendar-xlsx-v1"}),
        version=league.version,
        content_type=MULTIPART,
    )
    assert_problem(response, 400, "validation_error")
    assert b"invalid-fds-encoding" not in response.content
    assert league.read()["source_version"] == "1"
    assert not CompetitionImport.objects.exists()
