# SPDX-License-Identifier: AGPL-3.0-only

"""Bounded historical import formats, independent of persistence and HTTP."""

from .candidate import ImportCandidate, ImportFormat, ImportParseError
from .json_format import parse_fds_json
from .xlsx_calendar import parse_calendar_xlsx


def parse_source(raw: bytes, source_format: ImportFormat) -> ImportCandidate:
    if source_format == ImportFormat.XLSX:
        return parse_calendar_xlsx(raw)
    if source_format == ImportFormat.JSON:
        return parse_fds_json(raw)
    raise ImportParseError("Unsupported import format")
