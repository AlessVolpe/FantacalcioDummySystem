# SPDX-License-Identifier: AGPL-3.0-only

"""Bounded generated attacks and exact transport invariants."""

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fantacalciodummysystem.competitions.imports.candidate import (
    MAX_U32,
    ImportParseError,
    exact_tenths,
)
from fantacalciodummysystem.competitions.imports.json_format import parse_fds_json
from fantacalciodummysystem.competitions.imports.multipart import parse_multipart
from fantacalciodummysystem.competitions.imports.xlsx_calendar import (
    parse_calendar_xlsx,
)
from tests.competitions.test_historical_import_formats import workbook_bytes


def _document() -> dict[str, Any]:
    return {
        "format_version": 1,
        "season_start_year": 2026,
        "teams": [
            {"source_id": "a", "name": "A"},
            {"source_id": "b", "name": "B"},
        ],
        "rounds": [
            {
                "league_ordinal": 1,
                "serie_a_matchday": 4,
                "fixtures": [{"home_id": "a", "away_id": "b"}],
            }
        ],
        "scores": [
            {
                "team_id": identity,
                "serie_a_matchday": 4,
                "points_tenths": 0,
                "status": "FINAL",
            }
            for identity in ("a", "b")
        ],
    }


def _multipart(raw: bytes) -> bytes:
    return (
        b'--synthetic\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n'
        b'{}\r\n--synthetic\r\nContent-Disposition: form-data; name="file"; '
        b'filename="synthetic.json"\r\n\r\n' + raw + b"\r\n--synthetic--\r\n"
    )


@given(st.binary(max_size=512).filter(lambda raw: b"\r\n--synthetic" not in raw))
def test_multipart_preserves_arbitrary_file_bytes(raw: bytes) -> None:
    assert parse_multipart(
        "multipart/form-data; boundary=synthetic", _multipart(raw)
    ) == (raw, b"{}")


@given(st.integers(min_value=0, max_value=MAX_U32), st.integers(1, 9))
def test_decimal_extra_precision_is_not_rounded(value: int, digit: int) -> None:
    with pytest.raises(ImportParseError):
        exact_tenths(f"{value // 10}.{value % 10}{digit}")


@given(st.integers(min_value=0, max_value=MAX_U32), st.integers(0, 20))
def test_decimal_exponent_equivalence(value: int, zeros: int) -> None:
    assert exact_tenths(f"{value}{'0' * zeros}e-{zeros + 1}") == value


@given(
    st.one_of(
        st.none(),
        st.booleans(),
        st.text(max_size=32),
        st.floats(allow_nan=False, allow_infinity=False),
    )
)
def test_score_rejects_noninteger_json_values(value: object) -> None:
    document = _document()
    document["scores"][0]["points_tenths"] = value
    with pytest.raises(ImportParseError):
        parse_fds_json(json.dumps(document).encode())


@given(st.integers(min_value=1, max_value=MAX_U32))
def test_pending_score_cannot_carry_points(value: int) -> None:
    document = _document()
    document["scores"][0].update(points_tenths=value, status="PENDING")
    with pytest.raises(ImportParseError):
        parse_fds_json(json.dumps(document).encode())


@given(st.sampled_from(("teams", "rounds", "scores")), st.integers(0, 1))
def test_duplicate_source_records_are_rejected(section: str, index: int) -> None:
    document = _document()
    entries = document[section]
    entries.append(entries[index % len(entries)])
    with pytest.raises(ImportParseError):
        parse_fds_json(json.dumps(document).encode())


@given(st.binary(max_size=512))
def test_random_non_document_bytes_fail_safely(raw: bytes) -> None:
    # Prefix makes both a valid JSON source and ZIP archive impossible.
    with pytest.raises(ImportParseError):
        parse_fds_json(b"\x00" + raw)
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(b"not a ZIP\x00" + raw)


@given(st.integers(min_value=1, max_value=21))
def test_truncated_zip_end_record_fails_safely(count: int) -> None:
    raw = workbook_bytes(2, 1, 1)
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(raw[:-count])
