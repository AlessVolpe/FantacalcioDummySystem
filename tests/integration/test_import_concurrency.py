# SPDX-License-Identifier: AGPL-3.0-only

"""Exercise import races in both controlled serial orders on separate sessions."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from django.db import connection, connections, transaction
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.exceptions import (
    CompetitionAccessDenied,
    CompetitionNotFound,
    StaleSourceVersion,
)
from fantacalciodummysystem.competitions.imports.json_format import parse_fds_json
from fantacalciodummysystem.competitions.imports.services import (
    apply_import,
    preview_import,
)
from fantacalciodummysystem.competitions.lifecycle import activate_competition
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionImport,
    CompetitionRevision,
    Score,
    ScoreCorrection,
    Team,
)
from fantacalciodummysystem.competitions.revisions import freeze_revision
from fantacalciodummysystem.competitions.scores import correct_scores
from fantacalciodummysystem.competitions.scoring_validation import (
    ScoreInput,
    ScoreStatus,
)
from fantacalciodummysystem.competitions.services import (
    create_competition,
    delete_draft,
)
from fantacalciodummysystem.competitions.validators import CompetitionMetadata
from tests.integration.test_historical_import_api import _source

pytestmark = [pytest.mark.integration, pytest.mark.django_db(transaction=True)]


def _ordered_race(
    first: Callable[[], object], second: Callable[[], object]
) -> tuple[str, str]:
    """Hold first transaction until PostgreSQL confirms the second is blocked."""
    ready = Event()
    second_pid: Queue[int] = Queue(maxsize=1)

    def run(action: Callable[[], object]) -> str:
        try:
            action()
        except StaleSourceVersion:
            return "stale"
        except CompetitionNotFound:
            return "missing"
        except CompetitionAccessDenied:
            return "denied"
        return "ok"

    def first_worker() -> str:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '15s'")
                result = run(first)
                assert result == "ok"
                ready.set()
                pid = second_pid.get(timeout=10)
                deadline = monotonic() + 10
                # The first action has completed, but its row locks remain held.
                # Verify real database blocking, rather than relying on sleeps
                # to guess whether the competitor started its transaction.
                while monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))",
                            [pid],
                        )
                        blocked = cursor.fetchone()
                    if blocked is not None and blocked[0]:
                        return result
                    sleep(0.01)
                raise AssertionError(
                    "Competing operation did not block on first writer"
                )
        finally:
            ready.set()
            connections.close_all()

    def second_worker() -> str:
        try:
            assert ready.wait(timeout=10)
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    row = cursor.fetchone()
                assert row is not None
                second_pid.put(int(row[0]), timeout=5)
                return run(second)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(first_worker)
        right = pool.submit(second_worker)
        return left.result(timeout=30), right.result(timeout=30)


@pytest.mark.parametrize(
    "competitor",
    ["import", "correction", "freeze", "activate", "delete", "eligibility"],
)
@pytest.mark.parametrize("import_first", [True, False])
def test_import_competing_mutations(competitor: str, import_first: bool) -> None:
    owner = User.objects.create_user(
        f"{uuid4().hex}@example.com",
        display_name="Synthetic owner",
        email_verified_at=timezone.now(),
    )
    league = create_competition(
        actor_id=owner.id, metadata=CompetitionMetadata("Synthetic league", 2026)
    )
    actor, identity = owner.id, league.id
    first_candidate = parse_fds_json(_source())
    initial: dict[str, UUID | None] = {"a": None, "b": None}
    preview = preview_import(
        actor_id=actor,
        competition_id=identity,
        expected_source_version=1,
        candidate=first_candidate,
        mapping=initial,
    )
    token = preview["preview_token"]
    assert isinstance(token, str)
    applied = apply_import(
        actor_id=actor,
        competition_id=identity,
        expected_source_version=1,
        candidate=first_candidate,
        mapping=initial,
        preview_token=token,
        confirm_score_basis=True,
        confirm_result_status=True,
    )
    assert applied.source_version == 2
    a = Team.objects.get(competition_id=identity, name="Synthetic A").id
    b = Team.objects.get(competition_id=identity, name="Synthetic B").id
    mapping: dict[str, UUID | None] = {"a": a, "b": b}
    candidate = parse_fds_json(_source(second_final=True))
    preview = preview_import(
        actor_id=actor,
        competition_id=identity,
        expected_source_version=2,
        candidate=candidate,
        mapping=mapping,
    )
    token = preview["preview_token"]
    assert isinstance(token, str)

    def do_import() -> object:
        return apply_import(
            actor_id=actor,
            competition_id=identity,
            expected_source_version=2,
            candidate=candidate,
            mapping=mapping,
            preview_token=token,
            confirm_score_basis=True,
            confirm_result_status=True,
        )

    def other() -> object:
        if competitor == "import":
            return do_import()
        if competitor == "correction":
            return correct_scores(
                actor_id=actor,
                competition_id=identity,
                expected_source_version=2,
                scores=(ScoreInput(a, 4, 670, ScoreStatus.FINAL),),
                reason="Concurrent historical correction",
            )
        if competitor == "freeze":
            return freeze_revision(
                actor_id=actor,
                competition_id=identity,
                expected_source_version=2,
            )
        if competitor == "activate":
            return activate_competition(
                actor_id=actor,
                competition_id=identity,
                expected_source_version=2,
            )
        if competitor == "delete":
            return delete_draft(
                actor_id=actor,
                competition_id=identity,
                expected_source_version=2,
            )
        assert competitor == "eligibility"
        # Model the eligibility state write at the database boundary; UPDATE
        # obtains the same account row lock checked by the import service.
        assert User.objects.filter(pk=actor).update(is_active=False) == 1
        return None

    outcome = (
        _ordered_race(do_import, other)
        if import_first
        else _ordered_race(other, do_import)
    )
    expected_second = "stale"
    if competitor == "freeze" and not import_first:
        expected_second = "ok"
    elif competitor == "delete" and not import_first:
        expected_second = "missing"
    elif competitor == "eligibility":
        expected_second = "ok" if import_first else "denied"
    assert outcome == ("ok", expected_second)
    if competitor == "delete" and not import_first:
        assert not Competition.objects.filter(pk=identity).exists()
        assert not CompetitionImport.objects.filter(competition_id=identity).exists()
        assert not Score.objects.filter(competition_id=identity).exists()
        return

    imported = import_first or competitor in {"import", "freeze"}
    league.refresh_from_db()
    expected_version = 3 if imported or competitor in {"correction", "activate"} else 2
    assert league.source_version == expected_version
    assert CompetitionImport.objects.filter(competition_id=identity).count() == (
        2 if imported else 1
    )
    rows = Score.objects.filter(competition_id=identity)
    assert rows.count() == 4
    assert rows.filter(status=ScoreStatus.FINAL).count() == (4 if imported else 2)
    correction_won = competitor == "correction" and not import_first
    assert ScoreCorrection.objects.filter(competition_id=identity).count() == int(
        correction_won
    )
    assert rows.get(team_id=a, round__serie_a_matchday=4).points_tenths == (
        670 if correction_won else 665
    )
    assert league.status == (
        "active" if competitor == "activate" and not import_first else "draft"
    )
    if competitor == "freeze" and not import_first:
        revision = CompetitionRevision.objects.get(competition_id=identity)
        assert revision.source_version == 2
        assert (
            sum(row["status"] == "PENDING" for row in revision.snapshot["scores"]) == 2
        )
    else:
        assert not CompetitionRevision.objects.filter(competition_id=identity).exists()
    owner.refresh_from_db()
    assert owner.is_active == (competitor != "eligibility")
