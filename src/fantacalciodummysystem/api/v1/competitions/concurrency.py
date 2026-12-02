# SPDX-License-Identifier: AGPL-3.0-only

"""HTTP transport of optimistic aggregate versions."""

import re

from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from fantacalciodummysystem.competitions.validators import MAX_SOURCE_VERSION

EXPECTED_HEADER = "X-Expected-Source-Version"
VERSION_HEADER = "X-Source-Version"


def expected_version(request: Request) -> int:
    raw = request.headers.get(EXPECTED_HEADER, "")
    if re.fullmatch(r"[1-9][0-9]{0,18}", raw) is None:
        raise ValidationError("A canonical expected source version is required.")
    value = int(raw)
    if value > MAX_SOURCE_VERSION:
        raise ValidationError("Expected source version exceeds the supported range.")
    return value


def versioned(response: Response, version: int) -> Response:
    response[VERSION_HEADER] = str(version)
    return response
