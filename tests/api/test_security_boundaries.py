# SPDX-License-Identifier: AGPL-3.0-only

from secrets import token_urlsafe
from typing import Any
from unittest.mock import MagicMock

import pytest
from django.db import connection
from django.test import Client, RequestFactory, override_settings

from fantacalciodummysystem.accounts.throttles import client_ip
from fantacalciodummysystem.accounts.views import payload
from fantacalciodummysystem.api.exceptions import problem_exception_handler
from fantacalciodummysystem.api.problems import MEDIA_TYPE

BASE = "/api/v1/auth/"


@pytest.mark.parametrize(
    ("peer", "expected"),
    [
        ("invalid", "unknown"),
        ("", "unknown"),
        ("192.0.2.1", "192.0.2.1"),
        ("::ffff:192.0.2.1", "192.0.2.1"),
        ("2001:0db8:0:0::1", "2001:db8::1"),
    ],
)
def test_client_ip_trusts_only_normalized_direct_peer(peer: str, expected: str) -> None:
    request = RequestFactory().get(
        "/probe/", REMOTE_ADDR=peer, HTTP_X_FORWARDED_FOR="203.0.113.1"
    )
    assert client_ip(request) == expected
    request.META.pop("REMOTE_ADDR", None)
    assert client_ip(request) == "unknown"


@pytest.mark.parametrize("route", ["verify/", "password/confirm/"])
@override_settings(FDS_AUTH_EMAIL_ENABLED=False)
def test_disabled_email_completion_fails_before_database_access(route: str) -> None:
    browser = Client(enforce_csrf_checks=True)
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    response = browser.post(
        BASE + route, {}, content_type="application/json", HTTP_X_CSRFTOKEN=csrf
    )
    assert response.status_code == 503
    assert response["Content-Type"] == MEDIA_TYPE
    assert response.json()["code"] == "email_flow_unavailable"


def test_anonymous_password_change_is_rejected_with_valid_csrf() -> None:
    browser = Client(enforce_csrf_checks=True)
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    response = browser.post(
        BASE + "password/change/",
        {"current_password": token_urlsafe(32), "password": token_urlsafe(32)},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert response.status_code == 403
    assert response.json()["code"] == "authentication_required"


@override_settings(FDS_AUTH_EMAIL_ENABLED=True)
def test_recovery_completion_page_has_restrictive_headers() -> None:
    browser = Client()
    response = browser.get("/auth/reset-password/")
    assert response.status_code == 200
    assert b"/api/v1/auth/password/confirm/" in response.content
    assert b'autocomplete="new-password"' in response.content
    assert response["Cache-Control"] == "no-store"
    assert response["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response["Content-Security-Policy"]
    with override_settings(FDS_AUTH_EMAIL_ENABLED=False):
        assert browser.get("/auth/reset-password/").status_code == 503


@pytest.mark.parametrize(
    "raw", [b"[]", b"{}", b'{"password":123}', b'{"password":"\\u0000"}']
)
def test_legacy_auth_payload_requires_exact_string_fields(raw: bytes) -> None:
    request = RequestFactory().post("/probe/", raw, content_type="application/json")
    with pytest.raises(ValueError):
        payload(request, "password")


def test_profile_wrong_method_preserves_allow_header() -> None:
    response = Client().put(BASE + "me/", {}, content_type="application/json")
    assert response.status_code == 405
    assert response["Allow"] == "GET, PATCH"
    assert response["Content-Type"] == MEDIA_TYPE
    assert response.json()["code"] == "method_not_allowed"


def test_unexpected_readiness_result_is_not_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = MagicMock()
    cursor.__enter__.return_value.fetchone.return_value = None

    def unexpected() -> Any:
        return cursor

    monkeypatch.setattr(connection, "cursor", unexpected)
    response = Client().get("/api/v1/health/ready/")
    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"


def test_unhandled_exception_remains_unhandled() -> None:
    assert problem_exception_handler(RuntimeError("synthetic failure"), {}) is None
