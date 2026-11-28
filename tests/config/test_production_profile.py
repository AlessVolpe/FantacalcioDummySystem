# SPDX-License-Identifier: AGPL-3.0-only

import re
import runpy
import subprocess
import sys
from secrets import token_urlsafe
from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, override_settings

PRODUCTION = "fantacalciodummysystem.config.settings.production"


@pytest.fixture
def production_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "FDS_SECRET_KEY": token_urlsafe(64),
        "FDS_ALLOWED_HOSTS": "example.invalid",
        "FDS_DB_NAME": "synthetic_database",
        "FDS_DB_USER": "synthetic_role",
        "FDS_DB_PASSWORD": token_urlsafe(32),
        "FDS_DB_HOST": "db.example.invalid",
        "FDS_DB_PORT": "5432",
        "FDS_AUTH_EMAIL_ENABLED": "0",
        "FDS_AUTH_ORIGIN": "https://example.invalid",
        "FDS_EMAIL_HOST": "smtp.example.invalid",
        "FDS_EMAIL_HOST_USER": "synthetic_sender",
        "FDS_EMAIL_HOST_PASSWORD": token_urlsafe(32),
        "FDS_EMAIL_FROM": "sender@example.invalid",
    }.items():
        monkeypatch.setenv(name, value)


def production() -> dict[str, Any]:
    return runpy.run_module(PRODUCTION)


@pytest.mark.usefixtures("production_env")
def test_production_defaults_are_restrictive() -> None:
    config = production()
    assert not config["DEBUG"]
    assert config["ALLOWED_HOSTS"] == ["example.invalid"]
    for name in ("SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SECURE_SSL_REDIRECT"):
        assert config[name] is True
    assert config["SESSION_COOKIE_HTTPONLY"] is True
    assert config["SESSION_COOKIE_SAMESITE"] == config["CSRF_COOKIE_SAMESITE"] == "Lax"
    assert not config["FDS_AUTH_EMAIL_ENABLED"]
    assert not config["FDS_API_DOCS_ENABLED"]
    assert not config.get("SECURE_PROXY_SSL_HEADER")
    assert not config.get("USE_X_FORWARDED_HOST")
    assert not config.get("CSRF_TRUSTED_ORIGINS")


@pytest.mark.usefixtures("production_env")
@pytest.mark.parametrize(
    "name",
    [
        "FDS_SECRET_KEY",
        "FDS_ALLOWED_HOSTS",
        "FDS_DB_NAME",
        "FDS_DB_USER",
        "FDS_DB_PASSWORD",
        "FDS_DB_HOST",
        "FDS_DB_PORT",
    ],
)
@pytest.mark.parametrize("missing", [True, False])
def test_production_requires_environment(
    monkeypatch: pytest.MonkeyPatch, name: str, missing: bool
) -> None:
    if missing:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, " ")
    with pytest.raises(ImproperlyConfigured, match=name):
        production()


@pytest.mark.usefixtures("production_env")
@pytest.mark.parametrize("hosts", ["*", ".example.invalid", "https://example.invalid"])
def test_production_rejects_permissive_hosts(
    monkeypatch: pytest.MonkeyPatch, hosts: str
) -> None:
    monkeypatch.setenv("FDS_ALLOWED_HOSTS", hosts)
    with pytest.raises(ImproperlyConfigured, match="FDS_ALLOWED_HOSTS"):
        production()


@pytest.mark.usefixtures("production_env")
@pytest.mark.parametrize(
    "origin",
    [
        "http://example.invalid",
        "https://other.invalid",
        "https://example.invalid/path",
        "https://example.invalid?x=1",
        "https://example.invalid#fragment",
        "https://user@example.invalid",
        "https://example.invalid:invalid",
        "https://example.invalid:0",
    ],
)
def test_production_rejects_untrusted_email_origin(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setenv("FDS_AUTH_EMAIL_ENABLED", "1")
    monkeypatch.setenv("FDS_AUTH_ORIGIN", origin)
    with pytest.raises(ImproperlyConfigured, match="FDS_AUTH_ORIGIN"):
        production()


@pytest.mark.usefixtures("production_env")
@pytest.mark.parametrize(
    "name",
    [
        "FDS_EMAIL_HOST",
        "FDS_EMAIL_HOST_USER",
        "FDS_EMAIL_HOST_PASSWORD",
        "FDS_EMAIL_FROM",
    ],
)
def test_enabled_email_requires_configuration(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv("FDS_AUTH_EMAIL_ENABLED", "1")
    monkeypatch.delenv(name)
    with pytest.raises(ImproperlyConfigured, match=name):
        production()


@pytest.mark.usefixtures("production_env")
def test_enabled_email_uses_authenticated_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FDS_AUTH_EMAIL_ENABLED", "1")
    config = production()
    assert config["EMAIL_BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    assert config["EMAIL_USE_TLS"] is True
    assert config["EMAIL_PORT"] == 587
    assert config["EMAIL_TIMEOUT"] == 10


@pytest.mark.usefixtures("production_env")
def test_production_deployment_checks() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "manage.py",
            "check",
            "--deploy",
            "--fail-level",
            "ERROR",
            f"--settings={PRODUCTION}",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    warnings = set(re.findall(r"\(([\w]+\.[WE]\d+)\)", output))
    # HSTS is deliberately deferred until the actual TLS deployment is verified.
    assert warnings <= {"security.W004"}, output


@pytest.mark.usefixtures("production_env")
def test_production_http_boundary() -> None:
    config = production()
    with override_settings(
        ALLOWED_HOSTS=config["ALLOWED_HOSTS"],
        SECURE_SSL_REDIRECT=config["SECURE_SSL_REDIRECT"],
        CSRF_COOKIE_SECURE=config["CSRF_COOKIE_SECURE"],
        FDS_API_DOCS_ENABLED=config["FDS_API_DOCS_ENABLED"],
        DEBUG=config["DEBUG"],
    ):
        browser = Client()
        url = "/api/v1/auth/csrf/"
        response = browser.get(url, HTTP_HOST="example.invalid")
        assert response.status_code == 301
        assert response["Location"] == f"https://example.invalid{url}"
        response = browser.get(url, HTTP_HOST="example.invalid", secure=True)
        assert response.status_code == 200
        assert response.cookies["csrftoken"]["secure"]
        assert response.cookies["csrftoken"]["samesite"] == "Lax"
        response = browser.get(url, HTTP_HOST="unknown.invalid", secure=True)
        # Explicit host validation is required even for HTTPS requests.
        # Django's get_host() is exercised by CommonMiddleware.
        assert response.status_code == 400
        for route in ("schema/", "docs/", "redoc/"):
            assert (
                browser.get(
                    "/api/v1/" + route, HTTP_HOST="example.invalid", secure=True
                ).status_code
                == 404
            )
