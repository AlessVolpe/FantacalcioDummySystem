# SPDX-License-Identifier: AGPL-3.0-only

from typing import Any

from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler

from fantacalciodummysystem.competitions.exceptions import (
    CompetitionAccessDenied,
    CompetitionConflict,
    CompetitionNotFound,
    InvalidCompetition,
    StaleSourceVersion,
)

from .problems import MEDIA_TYPE, STATUS_CODES, problem_data


def problem_exception_handler(
    exc: Exception, context: dict[str, Any]
) -> Response | None:
    if isinstance(exc, StaleSourceVersion):
        return _domain_problem("stale_source_version", 409)
    if isinstance(exc, CompetitionConflict):
        return _domain_problem("conflict", 409)
    if isinstance(exc, CompetitionNotFound):
        return _domain_problem("not_found", 404)
    if isinstance(exc, CompetitionAccessDenied):
        return _domain_problem("permission_denied", 403)
    if isinstance(exc, InvalidCompetition):
        return _domain_problem("validation_error", 400)
    response = exception_handler(exc, context)
    if response is None:
        # Let Django handle unexpected exceptions and preserve logging/rollback.
        return None
    status = response.status_code
    code = STATUS_CODES.get(status, "http_error")
    if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
        code = "authentication_required"
    elif isinstance(exc, exceptions.ValidationError):
        code = "validation_error"
    # Never echo arbitrary serializer keys, raw validation values or exception text.
    response.data = problem_data(code, status)
    response.content_type = MEDIA_TYPE
    response["Cache-Control"] = "no-store"
    return response


def _domain_problem(code: str, status: int) -> Response:
    response = Response(
        problem_data(code, status), status=status, content_type=MEDIA_TYPE
    )
    response["Cache-Control"] = "no-store"
    return response
