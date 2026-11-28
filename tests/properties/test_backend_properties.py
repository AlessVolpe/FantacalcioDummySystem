# SPDX-License-Identifier: AGPL-3.0-only

"""Database-free invariants, not substitutes for account integration tests."""

import json
from io import BytesIO
from string import ascii_letters, digits
from typing import Any

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import RequestFactory
from hypothesis import example, given
from hypothesis import strategies as st
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.request import Request

from fantacalciodummysystem.accounts.managers import (
    canonical_email,
    validate_identity_email,
)
from fantacalciodummysystem.accounts.passwords import PasswordLengthLimit
from fantacalciodummysystem.accounts.views import password_value
from fantacalciodummysystem.api.pagination import BoundedPageNumberPagination
from fantacalciodummysystem.api.parsers import MAX_BODY, BodyTooLarge, StrictJSONParser
from fantacalciodummysystem.api.problems import MEDIA_TYPE, STATUS_CODES, problem
from fantacalciodummysystem.api.v1.serializers import DisplayNameSerializer

JSON_VALUES: st.SearchStrategy[Any] = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(min_value=-(2**53), max_value=2**53)
    | st.floats(width=32, allow_nan=False, allow_infinity=False)
    | st.text(max_size=24),
    lambda children: (
        st.lists(children, max_size=5)
        | st.dictionaries(st.text(max_size=12), children, max_size=5)
    ),
    max_leaves=20,
)


@given(st.text(max_size=300))
@example("  K@Example.COM  ")
def test_email_canonicalization_is_idempotent(value: str) -> None:
    canonical = canonical_email(value)
    assert canonical_email(canonical) == canonical
    stripped = value.strip()
    if stripped.isascii():
        assert canonical == stripped.lower()
    else:
        assert canonical == stripped  # Unicode identities must not alias ASCII.


@given(st.text(alphabet=ascii_letters + digits, min_size=1, max_size=64))
def test_canonical_ascii_identity_is_valid(local: str) -> None:
    address = canonical_email(f"  {local}@EXAMPLE.COM  ")
    validate_identity_email(address)
    assert address == f"{local.lower()}@example.com"


@given(JSON_VALUES)
def test_bounded_json_roundtrip(value: Any) -> None:
    raw = json.dumps(value, allow_nan=False).encode("utf-8")
    assert len(raw) <= MAX_BODY
    assert StrictJSONParser().parse(BytesIO(raw)) == value


@given(st.text(max_size=20), st.integers(), st.integers())
def test_duplicate_json_members_never_parse(key: str, first: int, second: int) -> None:
    member = json.dumps(key)
    raw = f"{{{member}:{first},{member}:{second}}}".encode()
    with pytest.raises(ParseError):
        StrictJSONParser().parse(BytesIO(raw))


@given(st.integers(min_value=309, max_value=10000), st.booleans())
def test_json_float_overflow_is_rejected(exponent: int, negative: bool) -> None:
    prefix = "-" if negative else ""
    raw = f"{prefix}1e{exponent}".encode("ascii")
    with pytest.raises(ParseError):
        StrictJSONParser().parse(BytesIO(raw))


@given(st.integers(min_value=1, max_value=512))
def test_oversized_json_is_rejected(extra: int) -> None:
    raw = b"0" + b" " * (MAX_BODY + extra - 1)
    with pytest.raises(BodyTooLarge):
        StrictJSONParser().parse(BytesIO(raw))


def test_json_size_limit_is_inclusive() -> None:
    raw = b"0" + b" " * (MAX_BODY - 1)
    assert StrictJSONParser().parse(BytesIO(raw)) == 0


@given(st.text(max_size=170))
@example("\x00")
@example("\ud800")
@example("x" * 150)
@example("x" * 151)
def test_display_name_contract(value: str) -> None:
    serializer = DisplayNameSerializer(data={"display_name": value})
    trimmed = value.strip()
    try:
        value.encode("utf-8")
    except UnicodeError:
        valid = False
    else:
        valid = "\x00" not in value and 1 <= len(trimmed) <= 150
    assert serializer.is_valid() == valid
    if valid:
        assert serializer.validated_data == {"display_name": trimmed}


@given(st.one_of(st.none(), st.booleans(), st.integers(), st.lists(st.integers())))
def test_display_name_never_coerces_non_strings(value: Any) -> None:
    assert not DisplayNameSerializer(data={"display_name": value}).is_valid()


@given(st.integers(min_value=-1000, max_value=1000))
@example(1)
@example(100)
@example(101)
def test_page_size_accepts_only_the_bounded_range(size: int) -> None:
    request = Request(RequestFactory().get("/probe/", {"page_size": str(size)}))
    paginator = BoundedPageNumberPagination()
    if 1 <= size <= 100:
        assert paginator.get_page_size(request) == size
    else:
        with pytest.raises(ValidationError):
            paginator.get_page_size(request)


@given(st.integers(min_value=1, max_value=100), st.integers(min_value=1, max_value=100))
def test_repeated_page_size_is_rejected(first: int, second: int) -> None:
    request = Request(
        RequestFactory().get(f"/probe/?page_size={first}&page_size={second}")
    )
    with pytest.raises(ValidationError):
        BoundedPageNumberPagination().get_page_size(request)


@given(st.sampled_from(sorted(STATUS_CODES)))
def test_problem_status_matches_http_response(status: int) -> None:
    code = STATUS_CODES[status]
    response = problem(code, status)
    body = json.loads(response.content)
    assert body["status"] == response.status_code == status
    assert body["code"] == code
    assert body["type"] == "about:blank"
    assert response["Content-Type"] == MEDIA_TYPE
    assert response["Cache-Control"] == "no-store"


@given(st.text(max_size=140))
@example("  password with spaces  ")
@example("x" * 128)
@example("x" * 129)
def test_password_length_and_preservation(value: str) -> None:
    if len(value) > 128:
        with pytest.raises(DjangoValidationError):
            PasswordLengthLimit().validate(value)
    else:
        PasswordLengthLimit().validate(value)
    # This is the existing-password parser, not the new-password policy.
    if 1 <= len(value) <= 128:
        assert password_value(value) == value
    else:
        with pytest.raises(ValueError):
            password_value(value)
