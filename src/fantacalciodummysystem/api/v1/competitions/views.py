# SPDX-License-Identifier: AGPL-3.0-only

"""Private HTTP resources over the existing locked competition services."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from django.db.models import Model, QuerySet
from django.http import HttpResponse
from django.urls import reverse
from rest_framework.exceptions import NotAuthenticated, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions import (
    calendar,
    lifecycle,
    revisions,
    roster,
    rules,
    scores,
    services,
    sporting_policy,
)
from fantacalciodummysystem.competitions.models import Competition
from fantacalciodummysystem.competitions.snapshot_serialization import canonical_bytes
from fantacalciodummysystem.competitions.snapshot_validation import classify_policy
from fantacalciodummysystem.competitions.validators import (
    MAX_SEASON_START_YEAR,
    MIN_SEASON_START_YEAR,
    CompetitionMetadata,
    CompetitionStatus,
)

from ...pagination import BoundedPageNumberPagination
from ...parsers import AggregateJSONParser
from . import projections as out
from . import schema as doc
from . import serializers as inp
from .concurrency import VERSION_HEADER, expected_version, versioned


def actor_id(request: Request) -> UUID:
    user = request.user
    if not isinstance(user, User):
        raise NotAuthenticated()
    return user.id


def validated(serializer: inp.StrictObjectSerializer) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def require_no_body(request: Request) -> None:
    if request.stream is not None:
        # DELETE has no body contract. Reject before invoking any parser.
        raise ValidationError("This operation does not accept a request body.")


def query_value(request: Request, key: str) -> str | None:
    values = request.query_params.getlist(key)
    if len(values) > 1:
        raise ValidationError("Repeated query parameter.")
    return values[0] if values else None


def check_query(request: Request, *extra: str) -> None:
    if not set(request.query_params) <= {"page", "page_size", *extra}:
        raise ValidationError("Unexpected query parameter.")


def page_response[T: Model](
    request: Request,
    queryset: QuerySet[T],
    project: Callable[[T], Any],
    *,
    source_version: int | None = None,
) -> Response:
    paginator = BoundedPageNumberPagination()
    page = paginator.paginate_queryset(queryset, request)
    if page is None:
        raise RuntimeError("Bounded pagination must be enabled")
    response = paginator.get_paginated_response([project(row) for row in page])
    if source_version is not None:
        response.data["source_version"] = str(source_version)
        versioned(response, source_version)
    return response


def competition_response(
    competition: Competition, *, status: int = 200, location: str | None = None
) -> Response:
    response = Response(out.CompetitionSerializer(competition).data, status=status)
    if location is not None:
        response["Location"] = location
    return versioned(response, competition.source_version)


def rules_response(snapshot: rules.RulesSnapshot | None, version: int) -> Response:
    return versioned(
        Response(
            out.RulesEnvelopeSerializer(
                {
                    "source_version": version,
                    "rules": snapshot,
                }
            ).data
        ),
        version,
    )


def policy_response(snapshot: sporting_policy.SportingPolicySnapshot) -> Response:
    return versioned(
        Response(
            out.PolicyEnvelopeSerializer(
                {
                    "source_version": snapshot.source_version,
                    "policy": snapshot.policy,
                    "native_compatibility": classify_policy(snapshot.policy).value,
                }
            ).data
        ),
        snapshot.source_version,
    )


class CompetitionListView(APIView):
    http_method_names = ["get", "post"]

    @doc.documented(
        doc.contract(
            "competitionList",
            "List owned competitions",
            "GET",
            scoped=False,
            response=doc.paginated(doc.COMPETITION, scoped=False),
            page=True,
            filters=True,
        )
    )
    def get(self, request: Request) -> Response:
        check_query(request, "status", "season_start_year")
        queryset = services.owned_competitions(actor_id=actor_id(request))
        status = query_value(request, "status")
        if status is not None:
            if status not in CompetitionStatus.values:
                raise ValidationError("Invalid competition status filter.")
            queryset = queryset.filter(status=status)
        year = query_value(request, "season_start_year")
        if year is not None:
            if (
                len(year) != 4
                or not year.isascii()
                or not year.isdecimal()
                or not MIN_SEASON_START_YEAR <= int(year) <= MAX_SEASON_START_YEAR
            ):
                raise ValidationError("Invalid season filter.")
            queryset = queryset.filter(season_start_year=int(year))
        return page_response(
            request,
            queryset.order_by("-created_at", "id"),
            lambda row: out.CompetitionSerializer(row).data,
        )

    @doc.documented(
        doc.contract(
            "competitionCreate",
            "Create a draft competition",
            "POST",
            scoped=False,
            request=doc.METADATA_CREATE,
            response=doc.COMPETITION,
            status=201,
        )
    )
    def post(self, request: Request) -> Response:
        data = validated(inp.MetadataCreateSerializer(data=request.data))
        competition = services.create_competition(
            actor_id=actor_id(request),
            metadata=CompetitionMetadata(
                data["name"], data["season_start_year"], data["description"]
            ),
        )
        return competition_response(
            competition,
            status=201,
            location=reverse(
                "competition-detail", kwargs={"competition_id": competition.id}
            ),
        )


class CompetitionDetailView(APIView):
    http_method_names = ["get", "patch", "delete"]

    @doc.documented(
        doc.contract(
            "competitionRead", "Read a competition", "GET", response=doc.COMPETITION
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        return competition_response(
            services.get_competition(
                actor_id=actor_id(request), competition_id=competition_id
            )
        )

    @doc.documented(
        doc.contract(
            "competitionUpdate",
            "Update competition metadata",
            "PATCH",
            request=doc.METADATA_PATCH,
            response=doc.COMPETITION,
        )
    )
    def patch(self, request: Request, competition_id: UUID) -> Response:
        actor = actor_id(request)
        version = expected_version(request)
        data = validated(inp.MetadataPatchSerializer(data=request.data))
        # Merge a partial transport patch with metadata under the aggregate lock.
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            updated = services.update_competition(
                actor_id=actor,
                competition_id=competition_id,
                expected_source_version=version,
                metadata=CompetitionMetadata(
                    data.get("name", current.name),
                    data.get("season_start_year", current.season_start_year),
                    data.get("description", current.description),
                ),
            )
            return competition_response(updated)

    @doc.documented(
        doc.contract(
            "competitionDelete",
            "Delete an eligible draft",
            "DELETE",
            status=204,
            deleted_parent=True,
        )
    )
    def delete(self, request: Request, competition_id: UUID) -> Response:
        require_no_body(request)
        services.delete_draft(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
        )
        return Response(status=204)


class TeamListView(APIView):
    http_method_names = ["get", "post"]

    @doc.documented(
        doc.contract(
            "competitionTeamsList",
            "List competition teams",
            "GET",
            response=doc.paginated(doc.TEAM, scoped=True),
            page=True,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        check_query(request)
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            return page_response(
                request,
                roster.list_teams(
                    actor_id=actor, competition_id=competition_id
                ).order_by("created_at", "id"),
                lambda row: out.TeamSerializer(row).data,
                source_version=current.source_version,
            )

    @doc.documented(
        doc.contract(
            "competitionTeamCreate",
            "Register a team",
            "POST",
            request=doc.TEAM_INPUT,
            response=doc.TEAM,
            status=201,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        data = validated(inp.TeamInputSerializer(data=request.data))
        team = roster.create_team(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            name=data["name"],
        )
        response = Response(out.TeamSerializer(team).data, status=201)
        response["Location"] = reverse(
            "competition-team-detail",
            kwargs={"competition_id": competition_id, "team_id": team.id},
        )
        return versioned(response, team.competition.source_version)


class TeamDetailView(APIView):
    http_method_names = ["get", "patch", "delete"]

    @doc.documented(
        doc.contract(
            "competitionTeamRead",
            "Read a team",
            "GET",
            child="team_id",
            response=doc.TEAM,
        )
    )
    def get(self, request: Request, competition_id: UUID, team_id: UUID) -> Response:
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            team = roster.get_team(
                actor_id=actor, competition_id=competition_id, team_id=team_id
            )
            return versioned(
                Response(out.TeamSerializer(team).data), current.source_version
            )

    @doc.documented(
        doc.contract(
            "competitionTeamRename",
            "Rename a team",
            "PATCH",
            child="team_id",
            request=doc.TEAM_INPUT,
            response=doc.TEAM,
        )
    )
    def patch(self, request: Request, competition_id: UUID, team_id: UUID) -> Response:
        data = validated(inp.TeamInputSerializer(data=request.data))
        team = roster.rename_team(
            actor_id=actor_id(request),
            competition_id=competition_id,
            team_id=team_id,
            expected_source_version=expected_version(request),
            name=data["name"],
        )
        return versioned(
            Response(out.TeamSerializer(team).data), team.competition.source_version
        )

    @doc.documented(
        doc.contract(
            "competitionTeamDelete",
            "Remove an eligible team",
            "DELETE",
            child="team_id",
            status=204,
        )
    )
    def delete(self, request: Request, competition_id: UUID, team_id: UUID) -> Response:
        require_no_body(request)
        competition = roster.delete_team(
            actor_id=actor_id(request),
            competition_id=competition_id,
            team_id=team_id,
            expected_source_version=expected_version(request),
        )
        return versioned(Response(status=204), competition.source_version)


class CalendarView(APIView):
    http_method_names = ["get", "put", "delete"]
    parser_classes = [AggregateJSONParser]

    @doc.documented(
        doc.contract(
            "competitionCalendarRead",
            "Read the original calendar",
            "GET",
            response=doc.CALENDAR,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        snapshot = calendar.get_original_calendar(
            actor_id=actor_id(request), competition_id=competition_id
        )
        return versioned(
            Response(out.CalendarSerializer(snapshot).data), snapshot.source_version
        )

    @doc.documented(
        doc.contract(
            "competitionCalendarReplace",
            "Replace the original calendar",
            "PUT",
            request=doc.CALENDAR_INPUT,
            response=doc.CALENDAR,
            aggregate_body=True,
        )
    )
    def put(self, request: Request, competition_id: UUID) -> Response:
        data = validated(inp.CalendarInputSerializer(data=request.data))
        snapshot = calendar.replace_original_calendar(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            rounds=inp.round_inputs(data),
        )
        return versioned(
            Response(out.CalendarSerializer(snapshot).data), snapshot.source_version
        )

    @doc.documented(
        doc.contract(
            "competitionCalendarClear",
            "Clear an eligible draft calendar",
            "DELETE",
            status=204,
        )
    )
    def delete(self, request: Request, competition_id: UUID) -> Response:
        require_no_body(request)
        snapshot = calendar.clear_original_calendar(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
        )
        return versioned(Response(status=204), snapshot.source_version)


class ScoresView(APIView):
    http_method_names = ["get", "patch"]
    parser_classes = [AggregateJSONParser]

    @doc.documented(
        doc.contract(
            "competitionScoresRead",
            "Read the historical score matrix",
            "GET",
            response=doc.SCORES,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        snapshot = scores.get_scores(
            actor_id=actor_id(request), competition_id=competition_id
        )
        return versioned(
            Response(out.ScoresSerializer(snapshot).data), snapshot.source_version
        )

    @doc.documented(
        doc.contract(
            "competitionScoresUpdate",
            "Update a score batch",
            "PATCH",
            request=doc.SCORES_INPUT,
            response=doc.SCORES,
            aggregate_body=True,
        )
    )
    def patch(self, request: Request, competition_id: UUID) -> Response:
        data = validated(inp.ScoresInputSerializer(data=request.data))
        snapshot = scores.update_scores(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            scores=inp.score_inputs(data),
        )
        return versioned(
            Response(out.ScoresSerializer(snapshot).data), snapshot.source_version
        )


class ScoreCorrectionsView(APIView):
    http_method_names = ["get", "post"]
    parser_classes = [AggregateJSONParser]

    @doc.documented(
        doc.contract(
            "competitionScoreCorrectionsList",
            "List historical score corrections",
            "GET",
            response=doc.paginated(doc.SCORE_CORRECTION, scoped=True),
            page=True,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        check_query(request)
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            return page_response(
                request,
                services.list_score_corrections(
                    actor_id=actor, competition_id=competition_id
                ),
                lambda row: out.ScoreCorrectionSerializer(row).data,
                source_version=current.source_version,
            )

    @doc.documented(
        doc.contract(
            "competitionScoreCorrect",
            "Explicitly correct historical observations",
            "POST",
            request=doc.CORRECTIONS_INPUT,
            response=doc.SCORES,
            aggregate_body=True,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        data = validated(inp.CorrectionsInputSerializer(data=request.data))
        snapshot = scores.correct_scores(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            scores=inp.score_inputs(data),
            reason=data["reason"],
        )
        return versioned(
            Response(out.ScoresSerializer(snapshot).data), snapshot.source_version
        )


class ScoreBasisView(APIView):
    http_method_names = ["put"]

    @doc.documented(
        doc.contract(
            "competitionScoreBasis",
            "Confirm or revoke score basis",
            "PUT",
            request=doc.BASIS,
            response=doc.COMPETITION,
        )
    )
    def put(self, request: Request, competition_id: UUID) -> Response:
        data = validated(inp.ScoreBasisSerializer(data=request.data))
        competition = scores.confirm_score_basis(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            confirmed=data["confirmed"],
        )
        return competition_response(competition)


class RulesView(APIView):
    http_method_names = ["get", "put"]

    @doc.documented(
        doc.contract(
            "competitionRulesRead",
            "Read effective match rules",
            "GET",
            response=doc.RULES,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            snapshot = rules.get_rules(actor_id=actor, competition_id=competition_id)
            return rules_response(snapshot, current.source_version)

    @doc.documented(
        doc.contract(
            "competitionRulesSet",
            "Configure explicit match rules or select a preset",
            "PUT",
            request=doc.RULE_INPUT,
            response=doc.RULES,
        )
    )
    def put(self, request: Request, competition_id: UUID) -> Response:
        actor = actor_id(request)
        version = expected_version(request)
        data = validated(inp.RulesInputSerializer(data=request.data))
        if data["mode"] == "preset":
            snapshot = rules.select_rule_preset(
                actor_id=actor,
                competition_id=competition_id,
                expected_source_version=version,
                preset=data["preset"],
            )
        else:
            snapshot = rules.set_rules(
                actor_id=actor,
                competition_id=competition_id,
                expected_source_version=version,
                configuration=inp.rule_input(data["configuration"]),
            )
        return rules_response(snapshot, snapshot.source_version)


class SportingPolicyView(APIView):
    http_method_names = ["get", "put", "delete"]

    @doc.documented(
        doc.contract(
            "competitionPolicyRead",
            "Read sporting policy and reference compatibility",
            "GET",
            response=doc.POLICY,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        return policy_response(
            sporting_policy.get_sporting_policy(
                actor_id=actor_id(request), competition_id=competition_id
            )
        )

    @doc.documented(
        doc.contract(
            "competitionPolicySet",
            "Configure declared or native-reference sporting policy",
            "PUT",
            request=doc.POLICY_INPUT,
            response=doc.POLICY,
        )
    )
    def put(self, request: Request, competition_id: UUID) -> Response:
        actor = actor_id(request)
        version = expected_version(request)
        data = validated(inp.PolicyInputSerializer(data=request.data))
        if data["mode"] == "native_reference":
            snapshot = sporting_policy.select_native_reference_policy(
                actor_id=actor,
                competition_id=competition_id,
                expected_source_version=version,
            )
        else:
            snapshot = sporting_policy.set_sporting_policy(
                actor_id=actor,
                competition_id=competition_id,
                expected_source_version=version,
                configuration=inp.policy_input(data["configuration"]),
            )
        return policy_response(snapshot)

    @doc.documented(
        doc.contract(
            "competitionPolicyClear",
            "Restore unknown sporting policy",
            "DELETE",
            status=204,
        )
    )
    def delete(self, request: Request, competition_id: UUID) -> Response:
        require_no_body(request)
        snapshot = sporting_policy.clear_sporting_policy(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
        )
        return versioned(Response(status=204), snapshot.source_version)


class ValidationView(APIView):
    http_method_names = ["get"]

    @doc.documented(
        doc.contract(
            "competitionValidate",
            "Read source validation report",
            "GET",
            response=doc.VALIDATION,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        report = lifecycle.validate_competition(
            actor_id=actor_id(request), competition_id=competition_id
        )
        return versioned(
            Response(out.ValidationSerializer(report).data), report.source_version
        )


def transition_response(
    request: Request,
    competition_id: UUID,
    transition: Callable[..., Competition],
    *,
    required_reason: bool = False,
) -> Response:
    data = validated(
        inp.RequiredReasonSerializer(data=request.data)
        if required_reason
        else inp.ReasonSerializer(data=request.data)
    )
    return competition_response(
        transition(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            reason=data["reason"],
        )
    )


class ActivateView(APIView):
    http_method_names = ["post"]

    @doc.documented(
        doc.contract(
            "competitionActivate",
            "Activate a valid competition",
            "POST",
            request=doc.OPTIONAL_REASON,
            response=doc.COMPETITION,
            optional_body=True,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        return transition_response(
            request, competition_id, lifecycle.activate_competition
        )


class CompleteView(APIView):
    http_method_names = ["post"]

    @doc.documented(
        doc.contract(
            "competitionComplete",
            "Complete an all-final competition",
            "POST",
            request=doc.OPTIONAL_REASON,
            response=doc.COMPETITION,
            optional_body=True,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        return transition_response(
            request, competition_id, lifecycle.complete_competition
        )


class ReopenView(APIView):
    http_method_names = ["post"]

    @doc.documented(
        doc.contract(
            "competitionReopen",
            "Reopen a completed competition",
            "POST",
            request=doc.REQUIRED_REASON,
            response=doc.COMPETITION,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        return transition_response(
            request, competition_id, lifecycle.reopen_competition, required_reason=True
        )


class ArchiveView(APIView):
    http_method_names = ["post"]

    @doc.documented(
        doc.contract(
            "competitionArchive",
            "Archive a competition",
            "POST",
            request=doc.OPTIONAL_REASON,
            response=doc.COMPETITION,
            optional_body=True,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        return transition_response(
            request, competition_id, services.archive_competition
        )


class LifecycleEventsView(APIView):
    http_method_names = ["get"]

    @doc.documented(
        doc.contract(
            "competitionLifecycleEvents",
            "List lifecycle events",
            "GET",
            response=doc.paginated(doc.LIFECYCLE_EVENT, scoped=True),
            page=True,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        check_query(request)
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            return page_response(
                request,
                services.list_lifecycle_events(
                    actor_id=actor, competition_id=competition_id
                ),
                lambda row: out.LifecycleEventSerializer(row).data,
                source_version=current.source_version,
            )


class RevisionListView(APIView):
    http_method_names = ["get", "post"]

    @doc.documented(
        doc.contract(
            "competitionRevisionList",
            "List immutable revision metadata",
            "GET",
            response=doc.paginated(doc.REVISION, scoped=True),
            page=True,
        )
    )
    def get(self, request: Request, competition_id: UUID) -> Response:
        check_query(request)
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            return page_response(
                request,
                revisions.list_revisions(
                    actor_id=actor, competition_id=competition_id
                ).order_by("-revision_number"),
                lambda row: out.RevisionSerializer(row).data,
                source_version=current.source_version,
            )

    @doc.documented(
        doc.contract(
            "competitionRevisionFreeze",
            "Freeze or reuse an immutable revision",
            "POST",
            request=doc.OPTIONAL_REASON,
            response=doc.REVISION,
            status=201,
            created_or_reused=True,
            optional_body=True,
        )
    )
    def post(self, request: Request, competition_id: UUID) -> Response:
        data = validated(inp.ReasonSerializer(data=request.data))
        result = revisions.freeze_revision_result(
            actor_id=actor_id(request),
            competition_id=competition_id,
            expected_source_version=expected_version(request),
            reason=data["reason"],
        )
        revision = result.revision
        response = Response(
            out.RevisionSerializer(revision).data, status=201 if result.created else 200
        )
        response["Location"] = reverse(
            "competition-revision-detail",
            kwargs={"competition_id": competition_id, "revision_id": revision.id},
        )
        return versioned(response, revision.source_version)


class RevisionDetailView(APIView):
    http_method_names = ["get"]

    @doc.documented(
        doc.contract(
            "competitionRevisionRead",
            "Read an integrity-verified immutable revision",
            "GET",
            child="revision_id",
            response=doc.REVISION_DETAIL,
        )
    )
    def get(
        self, request: Request, competition_id: UUID, revision_id: UUID
    ) -> Response:
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            revision = revisions.get_revision(
                actor_id=actor, competition_id=competition_id, revision_id=revision_id
            )
            return versioned(
                Response(out.RevisionDetailSerializer(revision).data),
                current.source_version,
            )


class SnapshotDownloadView(APIView):
    http_method_names = ["get"]

    @doc.documented(
        doc.contract(
            "competitionSnapshotDownload",
            "Download canonical FDS snapshot bytes",
            "GET",
            child="revision_id",
            response=doc.SNAPSHOT,
            download=True,
        )
    )
    def get(
        self, request: Request, competition_id: UUID, revision_id: UUID
    ) -> HttpResponse:
        actor = actor_id(request)
        with services.locked_source(
            actor_id=actor, competition_id=competition_id
        ) as current:
            revision = revisions.get_revision(
                actor_id=actor, competition_id=competition_id, revision_id=revision_id
            )
            response = HttpResponse(
                canonical_bytes(revision.snapshot), content_type="application/json"
            )
            response[VERSION_HEADER] = str(current.source_version)
            response["X-Content-SHA256"] = revision.content_sha256
            response["Content-Disposition"] = (
                f'attachment; filename="competition-{competition_id}-revision-{revision.revision_number}.json"'
            )
            return response
