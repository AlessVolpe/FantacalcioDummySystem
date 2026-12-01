# SPDX-License-Identifier: AGPL-3.0-only

from datetime import timedelta
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from django.test import Client, override_settings
from django.utils import timezone

from fantacalciodummysystem.accounts import lifecycle
from fantacalciodummysystem.accounts.models import AccountToken, AuthThrottle, User
from fantacalciodummysystem.api.problems import MEDIA_TYPE

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
BASE = "/api/v1/auth/"


def verified() -> tuple[User, str]:
    password = token_urlsafe(32)
    user = User.objects.create_user(
        "member@example.com",
        password,
        display_name="Member",
        email_verified_at=timezone.now(),
    )
    return user, password


@pytest.mark.parametrize("change", ["inactive", "unverified", "password", "generation"])
def test_reset_token_rejects_changed_account_state(client: Client, change: str) -> None:
    user, password = verified()
    raw = token_urlsafe(32)
    token = AccountToken.objects.create(
        email=user.email,
        purpose=lifecycle.RESET,
        digest=lifecycle.digest(raw),
        password_fingerprint=lifecycle.fingerprint(user),
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    if change == "inactive":
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif change == "unverified":
        user.email_verified_at = None
        user.save(update_fields=["email_verified_at"])
    elif change == "password":
        password = token_urlsafe(32)
        user.set_password(password)
        user.save(update_fields=["password"])
    else:
        user.session_generation = uuid4()
        user.save(update_fields=["session_generation"])
    response = client.post(
        BASE + "password/confirm/",
        {"token": raw, "password": token_urlsafe(32)},
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_token"
    assert response["Content-Type"] == MEDIA_TYPE
    assert User.objects.get(pk=user.pk).check_password(password)
    assert AccountToken.objects.filter(pk=token.pk).exists()


def test_zero_mail_deliveries_are_generic(
    client: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def no_delivery(*args: object, **kwargs: object) -> int:
        return 0

    monkeypatch.setattr(lifecycle, "send_mail", no_delivery)
    response = client.post(
        BASE + "register/",
        {"email": "new@example.com"},
        content_type="application/json",
    )
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert "Account email delivery failed" in caplog.text
    assert "new@example.com" not in caplog.text
    assert AccountToken.objects.filter(email="new@example.com").count() == 1
    assert not User.objects.exists()


@override_settings(FDS_AUTH_LIMITS={"login": (5, 2, 900)})
def test_login_ip_budget_survives_identity_and_forwarded_header_changes() -> None:
    user, password = verified()
    for i in range(2):
        response = Client().post(
            BASE + "login/",
            {"email": f"missing{i}@example.com", "password": token_urlsafe(32)},
            content_type="application/json",
            REMOTE_ADDR="192.0.2.1",
            HTTP_X_FORWARDED_FOR=f"198.51.100.{i + 1}",
        )
        assert response.status_code == 403
    response = Client().post(
        BASE + "login/",
        {"email": user.email, "password": password},
        content_type="application/json",
        REMOTE_ADDR="::ffff:192.0.2.1",
        HTTP_X_FORWARDED_FOR="203.0.113.1",
    )
    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited"
    assert (
        Client()
        .post(
            BASE + "login/",
            {"email": user.email, "password": password},
            content_type="application/json",
            REMOTE_ADDR="192.0.2.2",
        )
        .status_code
        == 204
    )


@override_settings(FDS_AUTH_LIMITS={"register": (3, 2, 3600)})
def test_registration_and_resend_share_ip_budget() -> None:
    for route, email in (
        ("register/", "one@example.com"),
        ("resend/", "two@example.com"),
    ):
        response = Client().post(
            BASE + route,
            {"email": email},
            content_type="application/json",
            REMOTE_ADDR="192.0.2.1",
        )
        assert response.status_code == 202
    response = Client().post(
        BASE + "register/",
        {"email": "three@example.com"},
        content_type="application/json",
        REMOTE_ADDR="192.0.2.1",
        HTTP_X_FORWARDED_FOR="203.0.113.1",
    )
    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited"
    assert AccountToken.objects.count() == 2
    assert not AccountToken.objects.filter(email="three@example.com").exists()


@override_settings(FDS_AUTH_LIMITS={"token": (0, 1, 900)})
def test_token_consumption_budget_is_shared_between_flows(client: Client) -> None:
    raw = token_urlsafe(32)
    response = client.post(
        BASE + "verify/",
        {"token": raw, "display_name": "Member", "password": token_urlsafe(32)},
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_token"
    empty_payload: dict[str, str] = {}
    for route, data in (
        ("verify/", {"display_name": "Member"}),
        ("password/confirm/", empty_payload),
    ):
        response = client.post(
            BASE + route,
            {"token": raw, "password": token_urlsafe(32), **data},
            content_type="application/json",
        )
        assert response.status_code == 429
        assert response.json()["code"] == "rate_limited"
    assert not User.objects.exists()
    assert AuthThrottle.objects.count() == 1


@pytest.mark.parametrize(
    ("token", "name"), [("bad", "Member"), ("x" * 43, " "), ("x" * 43, "x" * 151)]
)
def test_registration_rejects_invalid_token_and_name(
    client: Client, token: str, name: str
) -> None:
    response = client.post(
        BASE + "verify/",
        {"token": token, "display_name": name, "password": token_urlsafe(32)},
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    assert not User.objects.exists()
    assert not AccountToken.objects.exists()


def test_invalid_new_password_preserves_both_sessions(client: Client) -> None:
    user, password = verified()
    client.force_login(user)
    other = Client()
    other.force_login(user)
    response = client.post(
        BASE + "password/change/",
        {"current_password": password, "password": "x"},
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    assert User.objects.get(pk=user.pk).check_password(password)
    assert client.get(BASE + "me/").status_code == 200
    assert other.get(BASE + "me/").status_code == 200
