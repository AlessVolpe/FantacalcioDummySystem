# SPDX-License-Identifier: AGPL-3.0-only

"""Guarded PostgreSQL import workflow and immutable evidence integration."""

import json
from secrets import token_urlsafe
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionImport,
    CompetitionRevision,
    ScoreCorrection,
    Team,
)

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
BASE = "/api/v1/competitions/"


def _login(browser: Client) -> User:
    password = token_urlsafe(32)
    user = User.objects.create_user(
        f"{uuid4().hex}@example.com",
        password,
        display_name="Synthetic owner",
        email_verified_at=timezone.now(),
    )
    token = browser.get("/api/v1/auth/csrf/").json()["csrfToken"]
    response = browser.post(
        "/api/v1/auth/login/",
        {"email": user.email, "password": password},
        content_type="application/json",
        headers={"X-CSRFToken": token},
    )
    assert response.status_code == 204
    return user


def _source(*, first_points: int = 665, second_final: bool = False) -> bytes:
    return json.dumps(
        {
            "format_version": 1,
            "season_start_year": 2026,
            "teams": [
                {"source_id": "a", "name": "Synthetic A"},
                {"source_id": "b", "name": "Synthetic B"},
            ],
            "rounds": [
                {
                    "league_ordinal": 1,
                    "serie_a_matchday": 4,
                    "fixtures": [{"home_id": "a", "away_id": "b"}],
                },
                {
                    "league_ordinal": 2,
                    "serie_a_matchday": 5,
                    "fixtures": [{"home_id": "b", "away_id": "a"}],
                },
            ],
            "scores": [
                {
                    "team_id": "a",
                    "serie_a_matchday": 4,
                    "points_tenths": first_points,
                    "status": "FINAL",
                },
                {
                    "team_id": "b",
                    "serie_a_matchday": 4,
                    "points_tenths": 700,
                    "status": "FINAL",
                },
                {
                    "team_id": "a",
                    "serie_a_matchday": 5,
                    "points_tenths": 710 if second_final else 0,
                    "status": "FINAL" if second_final else "PENDING",
                },
                {
                    "team_id": "b",
                    "serie_a_matchday": 5,
                    "points_tenths": 640 if second_final else 0,
                    "status": "FINAL" if second_final else "PENDING",
                },
            ],
            "reported_results": [
                {
                    "serie_a_matchday": 4,
                    "home_id": "a",
                    "away_id": "b",
                    "home_goals": 1,
                    "away_goals": 2,
                }
            ],
            "rules": {"mode": "preset", "preset": "crd-default-v3.1.4"},
            "sporting_policy": {"mode": "native_reference"},
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _upload(
    browser: Client,
    path: str,
    raw: bytes,
    metadata: dict[str, Any],
    version: str,
    status: int,
) -> dict[str, Any]:
    token = browser.get("/api/v1/auth/csrf/").json()["csrfToken"]
    response = browser.post(
        path,
        {
            "file": SimpleUploadedFile(
                "synthetic.json", raw, content_type="application/json"
            ),
            "metadata": json.dumps(metadata),
        },
        headers={"X-CSRFToken": token, "X-Expected-Source-Version": version},
    )
    assert response.status_code == status, response.content
    return dict(response.json())


def _draft(browser: Client) -> str:
    token = browser.get("/api/v1/auth/csrf/").json()["csrfToken"]
    response = browser.post(
        BASE,
        {"name": "Synthetic league", "season_start_year": 2026},
        content_type="application/json",
        headers={"X-CSRFToken": token},
    )
    assert response.status_code == 201
    return BASE + str(response.json()["id"]) + "/"


def _apply_metadata(
    mapping: dict[str, str | None], token: str, **extra: Any
) -> dict[str, Any]:
    return {
        "format": "fds-json-v1",
        "mapping": mapping,
        "preview_token": token,
        "confirm_score_basis": True,
        "confirm_result_status": True,
        **extra,
    }


def test_preview_apply_reimport_and_revision_retention() -> None:
    browser = Client(enforce_csrf_checks=True)
    _login(browser)
    route = _draft(browser)
    raw = _source()
    initial: dict[str, str | None] = {"a": None, "b": None}
    preview = _upload(
        browser, route + "imports/preview/", raw, {"format": "fds-json-v1"}, "1", 200
    )
    assert preview["preview_token"] is None and preview["final_count"] == 2
    preview = _upload(
        browser,
        route + "imports/preview/",
        raw,
        {"format": "fds-json-v1", "mapping": initial},
        "1",
        200,
    )
    assert preview["plan"]["new_teams"] == 2
    assert not Team.objects.exists() and not CompetitionImport.objects.exists()
    applied = _upload(
        browser,
        route + "imports/apply/",
        raw,
        _apply_metadata(initial, preview["preview_token"]),
        "1",
        201,
    )
    assert applied["source_version"] == "2"
    team_rows = browser.get(route + "teams/").json()["results"]
    mapping: dict[str, str | None] = {
        "a": next(row["id"] for row in team_rows if row["name"] == "Synthetic A"),
        "b": next(row["id"] for row in team_rows if row["name"] == "Synthetic B"),
    }
    preview = _upload(
        browser,
        route + "imports/preview/",
        raw,
        {"format": "fds-json-v1", "mapping": mapping},
        "2",
        200,
    )
    reused = _upload(
        browser,
        route + "imports/apply/",
        raw,
        _apply_metadata(mapping, preview["preview_token"]),
        "2",
        200,
    )
    assert reused["record"]["id"] == applied["record"]["id"]
    assert CompetitionImport.objects.count() == 1
    csrf = browser.get("/api/v1/auth/csrf/").json()["csrfToken"]
    freeze = browser.post(
        route + "revisions/",
        {},
        content_type="application/json",
        headers={"X-CSRFToken": csrf, "X-Expected-Source-Version": "2"},
    )
    assert freeze.status_code == 201
    revision_id = UUID(freeze.json()["id"])
    revision = CompetitionRevision.objects.get(pk=revision_id)
    original_digest = revision.content_sha256
    original_snapshot = revision.snapshot
    assert len(original_snapshot["provenance"]["imports"]) == 1
    updated = _source(second_final=True)
    preview = _upload(
        browser,
        route + "imports/preview/",
        updated,
        {"format": "fds-json-v1", "mapping": mapping},
        "2",
        200,
    )
    assert preview["plan"]["newly_final"] == 2
    second = _upload(
        browser,
        route + "imports/apply/",
        updated,
        _apply_metadata(mapping, preview["preview_token"]),
        "2",
        201,
    )
    assert second["source_version"] == "3"
    revision.refresh_from_db()
    assert (
        revision.content_sha256 == original_digest
        and revision.snapshot == original_snapshot
    )
    assert set(str(row.id) for row in Team.objects.all()) == set(mapping.values())
    assert CompetitionImport.objects.count() == 2
    history = browser.get(route + "imports/").json()
    assert history["count"] == 2 and "evidence" not in history["results"][0]
    detail = browser.get(route + f"imports/{second['record']['id']}/").json()
    assert len(detail["evidence"]["score_observations"]) == 4
    other = Client(enforce_csrf_checks=True)
    _login(other)
    assert other.get(route + "imports/").status_code == 404
    assert other.get(route + f"imports/{second['record']['id']}/").status_code == 404


def test_preview_binding_corrections_and_rollback() -> None:
    browser = Client(enforce_csrf_checks=True)
    _login(browser)
    route = _draft(browser)
    raw = _source()
    mapping: dict[str, str | None] = {"a": None, "b": None}
    preview = _upload(
        browser,
        route + "imports/preview/",
        raw,
        {"format": "fds-json-v1", "mapping": mapping},
        "1",
        200,
    )
    metadata = _apply_metadata(mapping, preview["preview_token"])
    _upload(
        browser, route + "imports/apply/", _source(first_points=670), metadata, "1", 409
    )
    assert Competition.objects.get().source_version == 1 and not Team.objects.exists()
    _upload(browser, route + "imports/apply/", raw, metadata, "1", 201)
    mapping = {
        "a": str(Team.objects.get(name="Synthetic A").id),
        "b": str(Team.objects.get(name="Synthetic B").id),
    }
    updated = _source(first_points=670)
    preview = _upload(
        browser,
        route + "imports/preview/",
        updated,
        {"format": "fds-json-v1", "mapping": mapping},
        "2",
        200,
    )
    assert len(preview["plan"]["corrections"]) == 1
    _upload(
        browser,
        route + "imports/apply/",
        updated,
        _apply_metadata(mapping, preview["preview_token"]),
        "2",
        409,
    )
    assert not ScoreCorrection.objects.exists()
    _upload(
        browser,
        route + "imports/apply/",
        updated,
        _apply_metadata(
            mapping,
            preview["preview_token"],
            confirm_corrections=True,
            correction_reason="Provider correction",
        ),
        "2",
        201,
    )
    correction = ScoreCorrection.objects.get()
    assert (
        correction.source_version == 3
        and correction.old_points_tenths == 665
        and correction.new_points_tenths == 670
    )
    _upload(
        browser,
        route + "imports/apply/",
        updated,
        _apply_metadata(
            mapping,
            preview["preview_token"],
            confirm_corrections=True,
            correction_reason="Stale",
        ),
        "2",
        409,
    )
    assert Competition.objects.get().source_version == 3


def test_late_import_failure_rolls_back_aggregate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = Client(enforce_csrf_checks=True)
    _login(browser)
    route = _draft(browser)
    raw = _source()
    mapping: dict[str, str | None] = {"a": None, "b": None}
    preview = _upload(
        browser,
        route + "imports/preview/",
        raw,
        {"format": "fds-json-v1", "mapping": mapping},
        "1",
        200,
    )
    metadata = _apply_metadata(mapping, preview["preview_token"])

    def fail_record(**kwargs: Any) -> CompetitionImport:
        raise RuntimeError("Synthetic late import failure")

    with monkeypatch.context() as context:
        context.setattr(CompetitionImport.objects, "create", fail_record)
        with pytest.raises(RuntimeError, match="Synthetic late import failure"):
            _upload(browser, route + "imports/apply/", raw, metadata, "1", 201)
    assert Competition.objects.get().source_version == 1
    assert not Team.objects.exists() and not CompetitionImport.objects.exists()
    _upload(browser, route + "imports/apply/", raw, metadata, "1", 201)


@pytest.mark.parametrize(
    "metadata",
    [
        {},
        {"format": "unknown"},
        {"format": "fds-json-v1", "extra": True},
        {"format": "fds-json-v1", "mapping": {}},
        {"format": "fds-json-v1", "mapping": {"a": None, "b": "not-a-uuid"}},
    ],
)
def test_invalid_preview_metadata_is_rejected_without_mutation(
    metadata: dict[str, Any],
) -> None:
    browser = Client(enforce_csrf_checks=True)
    _login(browser)
    route = _draft(browser)
    problem = _upload(
        browser, route + "imports/preview/", _source(), metadata, "1", 400
    )
    assert problem["code"] == "validation_error"
    assert Competition.objects.get().source_version == 1
    assert not Team.objects.exists() and not CompetitionImport.objects.exists()


@pytest.mark.parametrize("field", ["confirm_score_basis", "confirm_result_status"])
def test_import_requires_both_explicit_confirmations(field: str) -> None:
    browser = Client(enforce_csrf_checks=True)
    _login(browser)
    route = _draft(browser)
    raw = _source()
    mapping: dict[str, str | None] = {"a": None, "b": None}
    preview = _upload(
        browser,
        route + "imports/preview/",
        raw,
        {"format": "fds-json-v1", "mapping": mapping},
        "1",
        200,
    )
    metadata = _apply_metadata(mapping, preview["preview_token"])
    metadata[field] = False
    problem = _upload(browser, route + "imports/apply/", raw, metadata, "1", 400)
    assert problem["code"] == "validation_error"
    assert Competition.objects.get().source_version == 1
    assert not Team.objects.exists() and not CompetitionImport.objects.exists()
    metadata[field] = True
    _upload(browser, route + "imports/apply/", raw, metadata, "1", 201)
