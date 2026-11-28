# SPDX-License-Identifier: AGPL-3.0-only

from secrets import token_urlsafe
from uuid import uuid4

import pytest
from django.contrib.sessions.models import Session
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone

from fantacalciodummysystem.accounts.admin import site
from fantacalciodummysystem.accounts.models import User

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
BASE = "/api/v1/auth/"
LOGIN = "/admin/login/"
CHANGE = "/admin/password_change/"


def administrator() -> tuple[User, str]:
    password = token_urlsafe(32)
    user = User.objects.create_superuser(
        "admin@example.com", password, display_name="Administrator"
    )
    return user, password


def admin_login(browser: Client, email: str, password: str) -> int:
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    response = browser.post(
        LOGIN,
        {"username": email, "password": password, "next": "/admin/"},
        HTTP_X_CSRFTOKEN=csrf,
    )
    return response.status_code


def test_admin_login_requires_csrf_and_rotates_session() -> None:
    user, password = administrator()
    browser = Client(enforce_csrf_checks=True)
    assert browser.get(LOGIN).status_code == 200
    assert (
        browser.post(LOGIN, {"username": user.email, "password": password}).status_code
        == 403
    )
    session = browser.session
    session["anonymous_probe"] = True
    session.save()
    original = session.session_key
    assert original is not None
    assert admin_login(browser, " ADMIN@EXAMPLE.COM ", password) == 302
    assert browser.session.session_key != original
    assert not Session.objects.filter(session_key=original).exists()
    assert browser.get("/admin/").status_code == 200
    assert browser.get(BASE + "me/").json()["id"] == str(user.pk)


@pytest.mark.parametrize(
    "restriction", ["nonstaff", "unverified", "disabled", "unicode"]
)
def test_admin_login_rejects_ineligible_identity(restriction: str) -> None:
    password = token_urlsafe(32)
    user = User.objects.create_user(
        "staff@example.com",
        password,
        display_name="Staff",
        is_staff=restriction != "nonstaff",
        is_active=restriction != "disabled",
        email_verified_at=None if restriction == "unverified" else timezone.now(),
    )
    email = "ｓtaff@example.com" if restriction == "unicode" else user.email
    browser = Client(enforce_csrf_checks=True)
    assert admin_login(browser, email, password) == 200
    assert browser.get(BASE + "me/").status_code == 403
    assert browser.get("/admin/").status_code == 302


@override_settings(FDS_AUTH_LIMITS={"login": (2, 10, 900)})
def test_admin_login_shares_public_authentication_budget() -> None:
    user, password = administrator()
    browser = Client(enforce_csrf_checks=True)
    assert admin_login(browser, user.email, "x" * 129) == 400
    assert admin_login(browser, user.email, token_urlsafe(32)) == 200
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    response = browser.post(
        BASE + "login/",
        {"email": user.email, "password": token_urlsafe(32)},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    assert response.status_code == 403
    assert admin_login(browser, user.email, password) == 429
    assert browser.get(BASE + "me/").status_code == 403


def test_admin_password_change_preserves_only_current_session() -> None:
    user, password = administrator()
    browser = Client(enforce_csrf_checks=True)
    other = Client()
    assert admin_login(browser, user.email, password) == 302
    other.force_login(user)
    assert browser.get(CHANGE).status_code == 200
    replacement = token_urlsafe(32)
    data = {
        "old_password": password,
        "new_password1": replacement,
        "new_password2": replacement,
    }
    assert browser.post(CHANGE, data).status_code == 403
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    original = browser.session.session_key
    assert browser.post(CHANGE, data, HTTP_X_CSRFTOKEN=csrf).status_code == 302
    user.refresh_from_db()
    assert user.check_password(replacement)
    assert not user.check_password(password)
    assert browser.session.session_key != original
    assert browser.get(BASE + "me/").status_code == 200
    assert other.get(BASE + "me/").status_code == 403


@override_settings(FDS_AUTH_LIMITS={"login": (2, 10, 900)})
def test_admin_password_change_rejects_invalid_input_and_throttles() -> None:
    user, password = administrator()
    browser = Client(enforce_csrf_checks=True)
    other = Client()
    assert admin_login(browser, user.email, password) == 302
    other.force_login(user)
    csrf = browser.get(BASE + "csrf/").json()["csrfToken"]
    replacement = token_urlsafe(32)
    data = {"new_password1": replacement, "new_password2": replacement}
    original = browser.session.session_key
    assert (
        browser.post(
            CHANGE, {**data, "old_password": "x" * 129}, HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 400
    )
    assert (
        browser.post(
            CHANGE, {**data, "old_password": token_urlsafe(32)}, HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 200
    )
    assert (
        browser.post(
            CHANGE,
            {"old_password": password, "new_password1": "x", "new_password2": "x"},
            HTTP_X_CSRFTOKEN=csrf,
        ).status_code
        == 200
    )
    assert (
        browser.post(
            CHANGE, {**data, "old_password": password}, HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 429
    )
    user.refresh_from_db()
    assert user.check_password(password)
    assert browser.session.session_key == original
    assert browser.get(BASE + "me/").status_code == 200
    assert other.get(BASE + "me/").status_code == 200


@pytest.mark.parametrize("change", ["deactivation", "generation"])
def test_admin_password_change_rejects_stale_account(change: str) -> None:
    user, password = administrator()
    # Simulate the security state changing after middleware loaded request.user,
    # but before the administrative handler acquires its row lock.
    request = RequestFactory().post(CHANGE, {"old_password": password})
    request.user = user
    if change == "deactivation":
        User.objects.filter(pk=user.pk).update(is_active=False)
    else:
        User.objects.filter(pk=user.pk).update(session_generation=uuid4())
    assert site.password_change(request).status_code == 403
    assert User.objects.get(pk=user.pk).check_password(password)


def test_unchanged_admin_activation_preserves_sessions() -> None:
    admin, _ = administrator()
    user = User.objects.create_user(
        "member@example.com", display_name="Member", email_verified_at=timezone.now()
    )
    browser = Client()
    browser.force_login(admin)
    member = Client()
    member.force_login(user)
    generation = user.session_generation
    route = f"/admin/accounts/user/{user.pk}/change/"
    assert browser.post(route, {"is_active": "on", "_save": "Save"}).status_code == 302
    user.refresh_from_db()
    assert user.is_active
    assert user.session_generation == generation
    assert member.get(BASE + "me/").status_code == 200
