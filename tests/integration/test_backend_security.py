# SPDX-License-Identifier: AGPL-3.0-only

from datetime import timedelta
from secrets import token_hex, token_urlsafe
from uuid import uuid4

import pytest
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from fantacalciodummysystem.accounts.models import AccountToken, AuthThrottle, User
from fantacalciodummysystem.accounts.sessions import GENERATION, SEEN, START
from fantacalciodummysystem.api.problems import MEDIA_TYPE

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
BASE = "/api/v1/auth/"


def verified() -> tuple[User, str]:
    password = token_urlsafe(32)
    return (
        User.objects.create_user(
            "verify@example.com",
            password,
            display_name="Verified",
            email_verified_at=timezone.now(),
        ),
        password,
    )


@pytest.mark.parametrize(
    "corruption",
    [
        "missing_start",
        "missing_seen",
        "noninteger_start",
        "noninteger_seen",
        "future_seen",
        "reversed_times",
        "wrong_generation",
        "missing_generation",
    ],
)
def test_corrupted_session_fails_closed(client: Client, corruption: str) -> None:
    user, _ = verified()
    client.force_login(user)
    session = client.session
    now = int(timezone.now().timestamp())
    if corruption == "missing_start":
        del session[START]
    elif corruption == "missing_seen":
        del session[SEEN]
    elif corruption == "noninteger_start":
        session[START] = str(now)
    elif corruption == "noninteger_seen":
        session[SEEN] = []
    elif corruption == "future_seen":
        session[SEEN] = now + 3600
    elif corruption == "reversed_times":
        session[SEEN] = session[START] - 1
    elif corruption == "wrong_generation":
        session[GENERATION] = str(uuid4())
    else:
        del session[GENERATION]
    session.save()
    response = client.get(BASE + "me/")
    assert response.status_code == 403
    assert response.json()["code"] == "authentication_required"
    assert SESSION_KEY not in client.session


def test_failed_password_change_preserves_sessions(client: Client) -> None:
    user, password = verified()
    client.force_login(user)
    other = Client()
    other.force_login(user)
    key = client.session.session_key
    response = client.post(
        BASE + "password/change/",
        {"current_password": token_urlsafe(32), "password": token_urlsafe(32)},
        content_type="application/json",
    )
    assert response.status_code == 403
    assert response.json()["code"] == "invalid_credentials"
    assert client.session.session_key == key
    assert client.get(BASE + "me/").status_code == 200
    assert other.get(BASE + "me/").status_code == 200
    assert User.objects.get(pk=user.pk).check_password(password)


def test_logout_rejects_replayed_session_cookie(client: Client) -> None:
    user, _ = verified()
    client.force_login(user)
    original = client.session.session_key
    assert original is not None
    assert client.post(BASE + "logout/").status_code == 204
    assert not Session.objects.filter(session_key=original).exists()
    replay = Client()
    replay.cookies["sessionid"] = original
    assert replay.get(BASE + "me/").status_code == 403


def test_cross_origin_csrf_is_rejected_even_with_valid_token() -> None:
    user, _ = verified()
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(user)
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    response = browser.patch(
        BASE + "me/",
        {"display_name": "Unauthorized"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_ORIGIN="https://other.invalid",
    )
    assert response.status_code == 403
    assert response["Content-Type"] == MEDIA_TYPE
    assert response.json()["code"] == "csrf_failed"
    assert User.objects.get(pk=user.pk).display_name == "Verified"


def test_cleanup_preserves_live_records_and_is_idempotent(client: Client) -> None:
    user, _ = verified()
    client.force_login(user)
    key = client.session.session_key
    assert key is not None
    now = timezone.now()
    expired = now - timedelta(minutes=1)
    future = now + timedelta(hours=1)
    expired_token = AccountToken.objects.create(
        email="expired@example.com",
        purpose="register",
        digest=token_hex(32),
        expires_at=expired,
    )
    live_token = AccountToken.objects.create(
        email="live@example.com",
        purpose="register",
        digest=token_hex(32),
        expires_at=future,
    )
    expired_throttle = AuthThrottle.objects.create(
        key=token_hex(32), count=1, expires_at=expired
    )
    live_throttle = AuthThrottle.objects.create(
        key=token_hex(32), count=2, expires_at=future
    )
    expired_session = Session.objects.create(
        session_key=token_hex(16), session_data="", expire_date=expired
    )
    for _ in range(2):
        call_command("cleanup_auth", verbosity=0)
        assert not AccountToken.objects.filter(pk=expired_token.pk).exists()
        assert not AuthThrottle.objects.filter(pk=expired_throttle.pk).exists()
        assert not Session.objects.filter(pk=expired_session.pk).exists()
        assert AccountToken.objects.filter(pk=live_token.pk).exists()
        assert AuthThrottle.objects.get(pk=live_throttle.pk).count == 2
        assert Session.objects.filter(session_key=key).exists()
        assert client.get(BASE + "me/").status_code == 200


@pytest.mark.parametrize(
    ("absolute", "elapsed", "expected"),
    [
        (False, 86400 - 1, 200),
        (False, 86400, 403),
        (True, 7 * 86400 - 1, 200),
        (True, 7 * 86400, 403),
    ],
)
def test_session_timeout_boundary(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    absolute: bool,
    elapsed: int,
    expected: int,
) -> None:
    user, _ = verified()
    start = timezone.now().replace(microsecond=0)
    current = start
    monkeypatch.setattr(timezone, "now", lambda: current)
    client.force_login(user)
    if absolute:
        session = client.session
        # Keep the inactivity window open to isolate the absolute timeout.
        session[SEEN] = int(start.timestamp()) + elapsed - 1
        session.save()
    current = start + timedelta(seconds=elapsed)
    assert client.get(BASE + "me/").status_code == expected
