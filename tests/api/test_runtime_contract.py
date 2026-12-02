# SPDX-License-Identifier: AGPL-3.0-only

"""Cross-check the initial OpenAPI operation set against observable HTTP behavior."""

from typing import Any

import pytest
from django.db import OperationalError, connection
from django.test import Client, RequestFactory, override_settings

from fantacalciodummysystem.accounts.views import payload
from fantacalciodummysystem.api.parsers import MAX_BODY
from fantacalciodummysystem.api.problems import MEDIA_TYPE

BASE = "/api/v1/"
# Public success/failure without a session or a CSRF header. Readiness is forced
# unavailable, so this contract check needs no live database.
EXPECTED = {
    ("get", "auth/csrf/"): 200,
    ("post", "auth/register/"): 403,
    ("post", "auth/resend/"): 403,
    ("post", "auth/verify/"): 403,
    ("post", "auth/login/"): 403,
    ("post", "auth/logout/"): 403,
    ("post", "auth/password/reset/"): 403,
    ("post", "auth/password/confirm/"): 403,
    ("post", "auth/password/change/"): 403,
    ("get", "auth/me/"): 403,
    ("patch", "auth/me/"): 403,
    ("get", "health/live/"): 200,
    ("get", "health/ready/"): 503,
}


def test_all_initial_operations_match_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> Any:
        raise OperationalError("synthetic diagnostic must not appear in HTTP response")

    monkeypatch.setattr(connection, "cursor", unavailable)
    with override_settings(FDS_API_DOCS_ENABLED=True):
        response = Client().get(
            BASE + "schema/",
            HTTP_ACCEPT="application/vnd.oai.openapi+json",
        )
    assert response.status_code == 200
    assert (
        response["Content-Type"].partition(";")[0] == "application/vnd.oai.openapi+json"
    )
    schema: dict[str, Any] = response.json()
    paths = schema["paths"]
    expected = {(method, BASE + path) for method, path in EXPECTED}
    actual = {
        (method, path)
        for path, item in paths.items()
        if not path.startswith(BASE + "competitions/")
        for method in item
        if method in {"get", "post", "patch", "put", "delete", "head", "options"}
    }
    assert actual == expected
    browser = Client(enforce_csrf_checks=True)
    for (method, route), status in EXPECTED.items():
        path = BASE + route
        if method == "get":
            response = browser.get(path)
        else:
            response = browser.generic(
                method.upper(), path, data=b"{}", content_type="application/json"
            )
        assert response.status_code == status, (method, path, response.status_code)
        assert response["Cache-Control"] == "no-store"
        assert response["Referrer-Policy"] == "no-referrer"
        contract = paths[path][method]["responses"][str(status)]
        if status >= 400:
            assert response["Content-Type"] == MEDIA_TYPE
            assert MEDIA_TYPE in contract["content"]
            body = response.json()
            assert body["status"] == status
            if method != "get":
                assert body["code"] == "csrf_failed"
            assert b"synthetic diagnostic" not in response.content
        else:
            assert response["Content-Type"] == "application/json"
            assert "application/json" in contract["content"]
        if method == "post":
            wrong_method = browser.get(path)
            assert wrong_method.status_code == 405
            assert wrong_method["Allow"] == "POST"
            assert wrong_method.json()["code"] == "method_not_allowed"


def test_auth_json_limit_boundary() -> None:
    factory = RequestFactory()
    body = b'{"password":"abc"}'
    padded = body + b" " * (MAX_BODY - len(body))
    request = factory.post("/probe/", padded, content_type="application/json")
    assert payload(request, "password") == {"password": "abc"}
    oversized = factory.post("/probe/", padded + b" ", content_type="application/json")
    with pytest.raises(ValueError):
        payload(oversized, "password")


@pytest.mark.parametrize(
    "raw", [b'{"password":"a","password":"b"}', b'{"password":NaN}', b"\xff"]
)
def test_auth_json_rejects_ambiguous_input(raw: bytes) -> None:
    request = RequestFactory().post("/probe/", raw, content_type="application/json")
    with pytest.raises(ValueError):
        payload(request, "password")
