# SPDX-License-Identifier: AGPL-3.0-only

import os
import runpy
from secrets import token_urlsafe

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler

SETTINGS = "fantacalciodummysystem.config.settings.static"
DEVELOPMENT = "fantacalciodummysystem.config.settings.development"


@pytest.fixture
def development_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "FDS_DEV_SECRET_KEY": token_urlsafe(64),
        "FDS_DEV_DB_NAME": "synthetic_database",
        "FDS_DEV_DB_USER": "synthetic_role",
        "FDS_DEV_DB_PASSWORD": token_urlsafe(32),
        "FDS_DEV_DB_HOST": "127.0.0.1",
        "FDS_DEV_DB_PORT": "5432",
    }.items():
        monkeypatch.setenv(name, value)


@pytest.mark.usefixtures("development_env")
def test_development_profile_defaults() -> None:
    config = runpy.run_module(DEVELOPMENT)
    assert config["DEBUG"] is True
    assert config["SECRET_KEY"] == os.environ["FDS_DEV_SECRET_KEY"]
    assert config["ALLOWED_HOSTS"] == ["localhost", "127.0.0.1", "[::1]"]
    assert config["DATABASES"]["default"]["ENGINE"] == "django.db.backends.postgresql"
    assert config["DATABASES"]["default"]["HOST"] == "127.0.0.1"
    assert config["EMAIL_BACKEND"] == "django.core.mail.backends.console.EmailBackend"
    assert config["FDS_AUTH_EMAIL_ENABLED"] is True
    assert config["FDS_AUTH_ORIGIN"] == "http://localhost:8000"
    assert config["FDS_API_DOCS_ENABLED"] is True


@pytest.mark.usefixtures("development_env")
def test_development_profile_rejects_nonlocal_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FDS_DEV_DB_HOST", "db.example.invalid")
    with pytest.raises(ImproperlyConfigured, match="loopback"):
        runpy.run_module(DEVELOPMENT)


@pytest.mark.parametrize(
    ("entrypoint", "handler"), [("asgi", ASGIHandler), ("wsgi", WSGIHandler)]
)
def test_application_entrypoint_initializes_under_static_settings(
    monkeypatch: pytest.MonkeyPatch,
    entrypoint: str,
    handler: type[ASGIHandler] | type[WSGIHandler],
) -> None:
    # pytest-django has already configured the static profile. Exercise the
    # actual handler construction without switching the global Django registry
    # or touching any database. Preserve the caller's explicit settings choice.
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", SETTINGS)
    module = runpy.run_module(f"fantacalciodummysystem.config.{entrypoint}")
    assert isinstance(module["application"], handler)
    assert os.environ["DJANGO_SETTINGS_MODULE"] == SETTINGS
