# SPDX-License-Identifier: AGPL-3.0-only

"""Private bounded multipart import endpoints."""

import re
from io import BytesIO
from typing import Any, override
from uuid import UUID

from django.urls import reverse
from rest_framework.exceptions import UnsupportedMediaType, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from fantacalciodummysystem.competitions import services as source_services
from fantacalciodummysystem.competitions.imports import parse_source
from fantacalciodummysystem.competitions.imports.candidate import (
    MAX_JSON_BYTES,
    MAX_REQUEST_BYTES,
    MAX_XLSX_BYTES,
    ImportCandidate,
    ImportFormat,
    checked_text,
    flag,
)
from fantacalciodummysystem.competitions.imports.multipart import (
    MAX_METADATA_BYTES,
    parse_multipart,
)
from fantacalciodummysystem.competitions.imports.services import (
    apply_import,
    get_import,
    list_imports,
    preview_import,
)
from fantacalciodummysystem.competitions.models import CompetitionImport

from ...parsers import BodyTooLarge, StrictJSONParser
from . import import_schema as spec
from . import schema as doc
from .concurrency import expected_version, versioned
from .views import actor_id, check_query, page_response


def _project(record: CompetitionImport) -> dict[str, object]:
    return {
        "id": str(record.id),
        "source_version": str(record.source_version),
        "source_format": record.source_format,
        "source_sha256": record.source_sha256,
        "created_by_id": str(record.created_by_id),
        "created_at": record.created_at,
    }


def _mapping(value: object) -> dict[str, UUID | None]:
    if not isinstance(value, dict) or not 2 <= len(value) <= 20:
        raise ValidationError("Explicit source team mapping is required.")
    result: dict[str, UUID | None] = {}
    for key, identity in value.items():
        source = checked_text(key, limit=255)
        if identity is None:
            result[source] = None
        elif isinstance(identity, str) and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", identity
        ):
            result[source] = UUID(identity)
        else:
            raise ValidationError("Invalid team mapping identity.")
    return result


class ImportMetadataParser(StrictJSONParser):
    max_body = MAX_METADATA_BYTES


def _upload(
    request: Request, raw_body: bytes, *, applying: bool
) -> tuple[ImportCandidate, dict[str, Any]]:
    content_type = request.content_type or ""
    if content_type.partition(";")[0].strip().lower() != "multipart/form-data":
        raise UnsupportedMediaType(content_type)
    raw, metadata = parse_multipart(content_type, raw_body)
    parsed: object = ImportMetadataParser().parse(BytesIO(metadata))
    allowed = {"format", "mapping"}
    required = {"format"}
    if applying:
        required.update(
            {"mapping", "preview_token", "confirm_score_basis", "confirm_result_status"}
        )
        allowed.update(
            required
            | {"confirm_corrections", "correction_reason", "confirm_season_change"}
        )
    if (
        not isinstance(parsed, dict)
        or not required <= parsed.keys()
        or not parsed.keys() <= allowed
    ):
        raise ValidationError("Invalid import metadata.")
    try:
        kind = ImportFormat(parsed["format"])
    except (ValueError, TypeError) as exc:
        raise ValidationError("Unsupported import format.") from exc
    limit = MAX_XLSX_BYTES if kind == ImportFormat.XLSX else MAX_JSON_BYTES
    if len(raw) > limit:
        raise BodyTooLarge()
    return parse_source(raw, kind), parsed


class ImportUploadView(APIView):
    parser_classes = [MultiPartParser]
    http_method_names = ["post"]

    _raw_body: bytes

    @override
    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        # Cache the complete bounded request before session-authenticated CSRF
        # consumes Django's POST stream. WSGI limits reads to Content-Length;
        # the deployment must additionally cap request buffering (e.g. ASGI).
        length = request.META.get("CONTENT_LENGTH", "0")
        if not isinstance(length, str) or re.fullmatch(r"[0-9]{1,10}", length) is None:
            raise ValidationError("A valid Content-Length is required.")
        if int(length) > MAX_REQUEST_BYTES:
            raise BodyTooLarge()
        self._raw_body = request.body
        if len(self._raw_body) > MAX_REQUEST_BYTES:
            raise BodyTooLarge()
        if len(self._raw_body) != int(length):
            raise ValidationError("Request length does not match Content-Length.")
        super().initial(request, *args, **kwargs)


class ImportPreviewView(ImportUploadView):
    @doc.documented(
        spec.upload_contract(
            "competitionImportPreview",
            "Preview an authorized historical import",
            spec.PREVIEW_METADATA,
            spec.PREVIEW,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        actor = actor_id(request)
        version = expected_version(request)
        source_services.get_competition(actor_id=actor, competition_id=competition_id)
        candidate, data = _upload(request, self._raw_body, applying=False)
        result = preview_import(
            actor_id=actor,
            competition_id=competition_id,
            expected_source_version=version,
            candidate=candidate,
            mapping=_mapping(data["mapping"]) if "mapping" in data else None,
        )
        return versioned(Response(result), version)


class ImportApplyView(ImportUploadView):
    @doc.documented(
        spec.upload_contract(
            "competitionImportApply",
            "Apply a confirmed historical import",
            spec.APPLY_METADATA,
            spec.APPLIED,
            applying=True,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        actor = actor_id(request)
        version = expected_version(request)
        source_services.get_competition(actor_id=actor, competition_id=competition_id)
        candidate, data = _upload(request, self._raw_body, applying=True)
        reason = data.get("correction_reason", "")
        if not isinstance(reason, str):
            raise ValidationError("Correction reason must be text.")
        result = apply_import(
            actor_id=actor,
            competition_id=competition_id,
            expected_source_version=version,
            candidate=candidate,
            mapping=_mapping(data["mapping"]),
            preview_token=checked_text(data["preview_token"], limit=2048),
            confirm_score_basis=flag(data["confirm_score_basis"]),
            confirm_result_status=flag(data["confirm_result_status"]),
            confirm_corrections=flag(data.get("confirm_corrections", False)),
            correction_reason=reason,
            confirm_season_change=flag(data.get("confirm_season_change", False)),
        )
        response = Response(
            {
                "source_version": str(result.source_version),
                "created": result.created,
                "record": _project(result.record),
            },
            status=201 if result.created else 200,
        )
        if result.created:
            response["Location"] = reverse(
                "competition-import-detail",
                kwargs={
                    "competition_id": competition_id,
                    "import_id": result.record.id,
                },
            )
        return versioned(response, result.source_version)


class ImportListView(APIView):
    http_method_names = ["get"]

    @doc.documented(
        doc.contract(
            "competitionImportList",
            "List effective imports",
            "GET",
            response=doc.paginated(spec.RECORD, scoped=True),
            page=True,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        check_query(request)
        actor = actor_id(request)
        with source_services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as competition:
            return page_response(
                request,
                list_imports(actor_id=actor, competition_id=competition_id),
                _project,
                source_version=competition.source_version,
            )


class ImportDetailView(APIView):
    http_method_names = ["get"]

    @doc.documented(
        doc.contract(
            "competitionImportRead",
            "Read import evidence",
            "GET",
            child="import_id",
            response=spec.DETAIL,
        )
    )
    def get(self, request: Request, competition_id: UUID, import_id: UUID) -> Response:
        actor = actor_id(request)
        with source_services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as competition:
            record = get_import(
                actor_id=actor, competition_id=competition_id, import_id=import_id
            )
            return versioned(
                Response({**_project(record), "evidence": record.evidence}),
                competition.source_version,
            )
