# SPDX-License-Identifier: AGPL-3.0-only

"""Exercise the complete private competition API against guarded PostgreSQL."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from threading import Barrier
from typing import Any, Protocol
from uuid import uuid4

import pytest
from django.db import connection, connections
from django.test import Client
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.api.parsers import MAX_AGGREGATE_BODY, MAX_BODY
from fantacalciodummysystem.api.problems import MEDIA_TYPE
from fantacalciodummysystem.competitions.models import Competition, CompetitionRevision
from fantacalciodummysystem.competitions.scoring_validation import CRD_DEFAULT_PRESET
from fantacalciodummysystem.competitions.snapshot_serialization import canonical_bytes

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
BASE = "/api/v1/competitions/"
AUTH = "/api/v1/auth/"


class BufferedResponse(Protocol):
    """The buffered HTTP response surface used by these test helpers."""

    @property
    def content(self) -> bytes: ...

    @property
    def status_code(self) -> int: ...

    def __getitem__(self, header: str, /) -> str: ...

    def __contains__(self, header: str, /) -> bool: ...


def decoded(response: BufferedResponse) -> dict[str, Any]:
    value = json.loads(response.content)
    assert isinstance(value, dict)
    return value


def assert_problem(response: BufferedResponse, status: int, code: str) -> None:
    assert response.status_code == status, response.content
    assert response["Content-Type"] == MEDIA_TYPE
    assert decoded(response)["code"] == code
    assert response["Cache-Control"] == "no-store"


class Browser:
    def __init__(self, *, staff: bool = False) -> None:
        self.client = Client(enforce_csrf_checks=True)
        password = token_urlsafe(32)
        self.user = User.objects.create_user(
            f"{uuid4().hex}@example.com",
            password,
            display_name="Researcher",
            email_verified_at=timezone.now(),
        )
        if staff:
            self.user.is_staff = True
            self.user.is_superuser = True
            self.user.save(update_fields=["is_staff", "is_superuser"])
        csrf = self.client.get(AUTH + "csrf/").json()["csrfToken"]
        response = self.client.post(
            AUTH + "login/",
            {"email": self.user.email, "password": password},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        assert response.status_code == 204
        self.csrf: str = self.client.get(AUTH + "csrf/").json()["csrfToken"]

    def send(
        self,
        method: str,
        path: str,
        payload: object = None,
        *,
        version: str | None = None,
        csrf: bool = True,
        content_type: str = "application/json",
    ) -> BufferedResponse:
        headers: dict[str, str] = {}
        if csrf:
            headers["X-CSRFToken"] = self.csrf
        if version is not None:
            headers["X-Expected-Source-Version"] = version
        raw = (
            payload
            if isinstance(payload, bytes)
            else (b"" if payload is None else json.dumps(payload).encode())
        )
        return self.client.generic(
            method, path, data=raw, content_type=content_type, headers=headers
        )


class League:
    def __init__(self, browser: Browser | None = None) -> None:
        self.browser = browser if browser is not None else Browser()
        created = self.browser.send(
            "POST", BASE, {"name": "Synthetic league", "season_start_year": 2026}
        )
        assert created.status_code == 201, created.content
        self.id: str = decoded(created)["id"]
        self.path = BASE + self.id + "/"
        self.version = "1"
        assert created["X-Source-Version"] == self.version
        assert created["Location"] == self.path

    def read(self, suffix: str = "", *, status: int = 200) -> dict[str, Any]:
        result = self.browser.send("GET", self.path + suffix)
        assert result.status_code == status, result.content
        if status == 200:
            assert result["X-Source-Version"] == self.version
        return decoded(result)

    def write(
        self, method: str, suffix: str, payload: object = None, *, status: int = 200
    ) -> BufferedResponse:
        response = self.browser.send(
            method, self.path + suffix, payload, version=self.version
        )
        assert response.status_code == status, response.content
        if "X-Source-Version" in response:
            self.version = response["X-Source-Version"]
        return response

    def team(self, name: str) -> str:
        response = self.write("POST", "teams/", {"name": name}, status=201)
        identity: str = decoded(response)["id"]
        assert response["Location"] == self.path + "teams/" + identity + "/"
        return identity

    def configure(self) -> tuple[str, str]:
        first, second = self.team("A"), self.team("B")
        self.write(
            "PUT",
            "calendar/",
            {
                "rounds": [
                    {
                        "league_ordinal": 1,
                        "serie_a_matchday": 4,
                        "fixtures": [{"home_team_id": first, "away_team_id": second}],
                    },
                    {
                        "league_ordinal": 2,
                        "serie_a_matchday": 6,
                        "fixtures": [{"home_team_id": second, "away_team_id": first}],
                    },
                ]
            },
        )
        self.write("PUT", "rules/", {"mode": "preset", "preset": CRD_DEFAULT_PRESET})
        self.write("PUT", "score-basis/", {"confirmed": True})
        return first, second


def test_full_resource_workflow_and_immutable_download() -> None:
    league = League()
    browser = league.browser
    assert league.read()["status"] == "draft"
    listing = browser.send(
        "GET", BASE + "?status=draft&season_start_year=2026&page_size=1"
    )
    assert decoded(listing)["count"] == 1
    assert decoded(listing)["results"][0]["id"] == league.id
    assert league.read("rules/") == {"source_version": "1", "rules": None}
    assert league.read("sporting-policy/")["native_compatibility"] == "unknown_policy"
    assert not league.read("validation/")["valid"]
    league.write("PATCH", "", {"description": "Private historical source"})
    assert league.version == "2"
    league.write("PATCH", "", {"description": "Private historical source"})
    assert league.version == "2"
    stale = browser.send("PATCH", league.path, {"name": "Stale"}, version="1")
    assert_problem(stale, 409, "stale_source_version")
    assert league.read()["name"] == "Synthetic league"
    removable = league.team("Temporary")
    league.write("DELETE", f"teams/{removable}/", status=204)
    a, b = league.configure()
    assert league.read("teams/?page_size=1")["count"] == 2
    team_detail = league.read(f"teams/{a}/")
    assert team_detail["name"] == "A"
    league.write("PATCH", f"teams/{a}/", {"name": "Renamed A"})
    assert league.read(f"teams/{a}/")["name"] == "Renamed A"
    calendar = league.read("calendar/")
    assert isinstance(calendar["rounds"][0]["id"], str)
    assert isinstance(calendar["rounds"][0]["fixtures"][0]["id"], str)
    assert calendar["rounds"][0]["fixtures"][0]["home_team_id"] == a
    matrix = league.read("scores/")
    assert len(matrix["scores"]) == 4
    assert all(
        item["status"] == "PENDING" and item["points_tenths"] == 0
        for item in matrix["scores"]
    )
    configured_rules = league.read("rules/")["rules"]["configuration"]
    league.write("PUT", "rules/", {"mode": "custom", "configuration": configured_rules})
    assert league.read("rules/")["rules"]["preset"] == ""
    league.write("PUT", "sporting-policy/", {"mode": "native_reference"})
    assert (
        league.read("sporting-policy/")["native_compatibility"]
        == "reference_compatible"
    )
    league.write("DELETE", "sporting-policy/", status=204)
    assert league.read("sporting-policy/")["policy"] is None
    league.write(
        "PUT",
        "sporting-policy/",
        {
            "mode": "custom",
            "configuration": {
                "win_points": 3,
                "draw_points": 1,
                "loss_points": 0,
                "ranking_criteria": [
                    "championship_points",
                    "fantasy_total",
                    "goal_difference",
                    "head_to_head",
                ],
            },
        },
    )
    assert (
        league.read("sporting-policy/")["native_compatibility"] == "unsupported_policy"
    )
    assert league.read("validation/")["valid"]
    league.write("POST", "activate/", {})
    assert league.read()["status"] == "active"
    assert_problem(
        browser.send("POST", league.path + "complete/", {}, version=league.version),
        409,
        "conflict",
    )
    batch = [
        {
            "team_id": item,
            "serie_a_matchday": day,
            "points_tenths": 665,
            "status": "FINAL",
        }
        for day in (4, 6)
        for item in (a, b)
    ]
    league.write("PATCH", "scores/", {"scores": batch})
    assert league.read("validation/")["all_final"]
    correction = {**batch[0], "points_tenths": 670}
    assert_problem(
        browser.send(
            "PATCH",
            league.path + "scores/",
            {"scores": [correction]},
            version=league.version,
        ),
        409,
        "conflict",
    )
    league.write(
        "POST",
        "scores/corrections/",
        {"scores": [correction], "reason": "Official correction"},
    )
    history = league.read("scores/corrections/")
    assert history["count"] == 1
    assert history["results"][0]["old_points_tenths"] == 665
    assert history["results"][0]["new_points_tenths"] == 670
    league.write("POST", "complete/", {})
    assert league.read()["status"] == "completed"
    freeze_version = league.version
    created = league.write("POST", "revisions/", {"reason": "First freeze"}, status=201)
    revision = decoded(created)
    assert revision["revision_number"] == "1"
    assert revision["source_version"] == freeze_version == league.version
    assert "snapshot" not in revision
    path = f"revisions/{revision['id']}/"
    assert created["Location"] == league.path + path
    reused = league.write("POST", "revisions/", {"reason": "Ignored repeat"})
    assert decoded(reused) == revision
    assert league.read("revisions/")["results"] == [revision]
    detail = league.read(path)
    download = browser.send("GET", league.path + path + "snapshot/")
    assert download.status_code == 200
    assert download.content == canonical_bytes(detail["snapshot"])
    assert (
        hashlib.sha256(download.content).hexdigest()
        == revision["content_sha256"]
        == download["X-Content-SHA256"]
    )
    assert download["Content-Disposition"].startswith("attachment;")
    assert download["Cache-Control"] == "no-store"
    assert_problem(
        browser.send("POST", league.path + "reopen/", {}, version=league.version),
        400,
        "validation_error",
    )
    league.write("POST", "reopen/", {"reason": "Historical correction"})
    league.write("PATCH", "", {"name": "New league name"})
    league.write("POST", "archive/", {})
    assert league.read()["status"] == "archived"
    old = league.read(path)
    assert old["source_version"] == freeze_version
    assert old["snapshot"]["competition"]["name"] == "Synthetic league"
    assert old["snapshot"]["teams"][0]["name"] in {"Renamed A", "B"}
    assert league.read("lifecycle-events/")["results"][0]["to_status"] == "archived"
    assert_problem(
        browser.send("POST", league.path + "revisions/", {}, version=league.version),
        409,
        "conflict",
    )


def test_ownership_csrf_and_strict_transport() -> None:
    league = League()
    browser = league.browser
    a, _ = league.configure()
    foreign = League(Browser(staff=True))
    for suffix in (
        "",
        "teams/",
        "calendar/",
        "scores/",
        "rules/",
        "sporting-policy/",
        "validation/",
        "revisions/",
        "lifecycle-events/",
        "scores/corrections/",
    ):
        assert_problem(
            foreign.browser.send("GET", league.path + suffix), 404, "not_found"
        )
    assert_problem(
        foreign.browser.send(
            "PATCH", league.path, {"name": "Unauthorized"}, version=league.version
        ),
        404,
        "not_found",
    )
    assert_problem(
        foreign.browser.send("GET", foreign.path + f"teams/{a}/"), 404, "not_found"
    )
    assert_problem(
        browser.send(
            "PATCH",
            league.path,
            {"name": "No csrf"},
            version=league.version,
            csrf=False,
        ),
        403,
        "permission_denied",
    )
    assert_problem(
        browser.send("PATCH", league.path, {"name": "No version"}),
        400,
        "validation_error",
    )
    assert_problem(
        browser.send(
            "PATCH", league.path, {"source_version": "3"}, version=league.version
        ),
        400,
        "validation_error",
    )
    assert_problem(
        browser.send(
            "PATCH", league.path, b'{"name":"a","name":"b"}', version=league.version
        ),
        400,
        "invalid_input",
    )
    assert_problem(
        browser.send(
            "PATCH",
            league.path,
            b"name=x",
            version=league.version,
            content_type="application/x-www-form-urlencoded",
        ),
        415,
        "unsupported_media_type",
    )
    assert_problem(
        browser.send("GET", BASE + "?status=unknown"), 400, "validation_error"
    )
    assert_problem(
        browser.send("GET", BASE + "?page_size=101"), 400, "validation_error"
    )
    assert_problem(
        browser.send("GET", BASE + "?status=draft&status=active"),
        400,
        "validation_error",
    )
    assert_problem(
        browser.send("GET", BASE + "?owner_id=ignored"), 400, "validation_error"
    )
    assert_problem(
        browser.send("GET", league.path + "teams/?page=99"), 404, "not_found"
    )
    assert_problem(
        browser.send("PATCH", league.path + "validation/", {}, version=league.version),
        405,
        "method_not_allowed",
    )
    assert league.read()["source_version"] == league.version
    assert league.read()["name"] == "Synthetic league"


def test_clear_delete_and_revision_protection() -> None:
    league = League()
    league.configure()
    assert_problem(
        league.browser.send(
            "DELETE", league.path + "calendar/", {}, version=league.version
        ),
        400,
        "validation_error",
    )
    league.write("DELETE", "calendar/", status=204)
    assert league.read("scores/")["scores"] == []
    assert league.read("calendar/")["rounds"] == []
    league.write("DELETE", "", status=204)
    assert not Competition.objects.filter(pk=league.id).exists()
    protected = League(league.browser)
    protected.configure()
    protected.write("POST", "revisions/", status=201)
    assert_problem(
        protected.browser.send("DELETE", protected.path, version=protected.version),
        409,
        "conflict",
    )
    assert Competition.objects.filter(pk=protected.id).exists()


def test_maximum_aggregate_requests_and_ordinary_size_limit() -> None:
    league = League()
    ids = [league.team(f"Team {index}") for index in range(20)]
    pairs = [
        {"home_team_id": ids[i], "away_team_id": ids[i + 1]} for i in range(0, 20, 2)
    ]
    calendar = {
        "rounds": [
            {"league_ordinal": day, "serie_a_matchday": day, "fixtures": pairs}
            for day in range(1, 39)
        ]
    }
    raw = json.dumps(calendar).encode()
    assert MAX_BODY < len(raw) < MAX_AGGREGATE_BODY
    padded = raw + b" " * (MAX_AGGREGATE_BODY - len(raw))
    too_large = league.browser.send(
        "PUT", league.path + "calendar/", padded + b" ", version=league.version
    )
    assert_problem(too_large, 413, "payload_too_large")
    league.write("PUT", "calendar/", padded)
    assert len(league.read("calendar/")["rounds"]) == 38
    assert len(league.read("scores/")["scores"]) == 760
    payload = {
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
    raw_scores = json.dumps(payload).encode()
    assert MAX_BODY < len(raw_scores) < MAX_AGGREGATE_BODY
    response = league.write("PATCH", "scores/", raw_scores)
    assert len(decoded(response)["scores"]) == 760
    metadata = b'{"name":"Synthetic league"}'
    oversized = metadata + b" " * (MAX_BODY + 1 - len(metadata))
    assert_problem(
        league.browser.send("PATCH", league.path, oversized, version=league.version),
        413,
        "payload_too_large",
    )
    assert league.read()["source_version"] == league.version


@pytest.mark.django_db(transaction=True)
def test_concurrent_revision_http_creation_and_reuse() -> None:
    league = League()
    league.configure()
    barrier = Barrier(2, timeout=10)
    cookies = league.browser.client.cookies.copy()
    csrf = league.browser.csrf
    version = league.version
    path = league.path + "revisions/"

    def worker() -> tuple[int, str]:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '10s'")
            client = Client(enforce_csrf_checks=True)
            client.cookies.update(cookies)
            barrier.wait()
            response = client.post(
                path,
                {},
                content_type="application/json",
                HTTP_X_CSRFTOKEN=csrf,
                HTTP_X_EXPECTED_SOURCE_VERSION=version,
            )
            assert response.status_code in (200, 201), response.content
            identity: str = decoded(response)["id"]
            return response.status_code, identity
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        first, second = (future.result(timeout=20) for future in futures)
    assert {first[0], second[0]} == {200, 201}
    assert first[1] == second[1]
    assert CompetitionRevision.objects.filter(competition_id=league.id).count() == 1
