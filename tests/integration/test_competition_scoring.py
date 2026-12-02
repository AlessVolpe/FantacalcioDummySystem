# SPDX-License-Identifier: AGPL-3.0-only

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from django.db import IntegrityError, connections, transaction
from django.utils import timezone

from fantacalciodummysystem.accounts.models import User
from fantacalciodummysystem.competitions.calendar import (
    clear_original_calendar,
    replace_original_calendar,
)
from fantacalciodummysystem.competitions.calendar_validation import (
    FixtureInput,
    RoundInput,
)
from fantacalciodummysystem.competitions.exceptions import (
    CompetitionConflict,
    CompetitionNotFound,
    InvalidCompetition,
    StaleSourceVersion,
)
from fantacalciodummysystem.competitions.lifecycle import (
    ValidationIssue,
    activate_competition,
    complete_competition,
    reopen_competition,
    validate_competition,
)
from fantacalciodummysystem.competitions.models import (
    Competition,
    CompetitionLifecycleEvent,
    CompetitionRules,
    Round,
    Score,
    ScoreCorrection,
    Team,
)
from fantacalciodummysystem.competitions.roster import create_team
from fantacalciodummysystem.competitions.rules import (
    get_rules,
    select_rule_preset,
    set_rules,
)
from fantacalciodummysystem.competitions.scores import (
    confirm_score_basis,
    correct_scores,
    get_scores,
    update_scores,
)
from fantacalciodummysystem.competitions.scoring_validation import (
    CRD_DEFAULT_PRESET,
    CRD_DEFAULT_RULES,
    MAX_U32,
    ScoreInput,
    ScoreStatus,
)
from fantacalciodummysystem.competitions.services import (
    archive_competition,
    create_competition,
    delete_draft,
)
from fantacalciodummysystem.competitions.validators import (
    CompetitionMetadata,
    CompetitionStatus,
)

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


def league() -> tuple[Competition, tuple[Team, Team]]:
    owner = User.objects.create_user(
        f"{uuid4().hex}@example.com",
        display_name="Owner",
        email_verified_at=timezone.now(),
    )
    competition = create_competition(
        actor_id=owner.id, metadata=CompetitionMetadata("League", 2026)
    )
    a = create_team(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=1,
        name="A",
    )
    b = create_team(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=2,
        name="B",
    )
    replace_original_calendar(
        actor_id=owner.id,
        competition_id=competition.id,
        expected_source_version=3,
        rounds=(
            RoundInput(1, 4, (FixtureInput(a.id, b.id),)),
            RoundInput(2, 6, (FixtureInput(b.id, a.id),)),
        ),
    )
    competition.refresh_from_db()
    return competition, (a, b)


def version(competition: Competition) -> int:
    competition.refresh_from_db()
    return competition.source_version


def configure(competition: Competition) -> None:
    select_rule_preset(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=version(competition),
        preset=CRD_DEFAULT_PRESET,
    )
    confirm_score_basis(
        actor_id=competition.owner_id,
        competition_id=competition.id,
        expected_source_version=version(competition),
    )
    competition.refresh_from_db()


def test_lifecycle_and_score_matrix() -> None:
    c, _ = league()
    report = validate_competition(actor_id=c.owner_id, competition_id=c.id)
    assert report.expected_scores == report.pending_count == 4
    assert set(report.issues) == {ValidationIssue.RULES, ValidationIssue.BASIS}
    with pytest.raises(CompetitionConflict):
        activate_competition(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=c.source_version,
        )
    configure(c)
    active = activate_competition(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=c.source_version,
    )
    assert active.status == CompetitionStatus.ACTIVE
    with pytest.raises(CompetitionConflict):
        complete_competition(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=active.source_version,
        )
    scores = get_scores(actor_id=c.owner_id, competition_id=c.id)
    final = tuple(replace(item, status=ScoreStatus.FINAL) for item in scores.scores)
    update = update_scores(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=scores.source_version,
        scores=final,
    )
    assert update.source_version == scores.source_version + 1
    assert (
        update_scores(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=update.source_version,
            scores=final,
        )
        == update
    )
    report = validate_competition(actor_id=c.owner_id, competition_id=c.id)
    assert report.all_final and report.finalized_prefix_rounds == 2
    completed = complete_competition(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=update.source_version,
    )
    assert completed.status == CompetitionStatus.COMPLETED
    with pytest.raises(CompetitionConflict):
        correct_scores(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=completed.source_version,
            scores=(final[0],),
            reason="Correction",
        )
    with pytest.raises(InvalidCompetition):
        reopen_competition(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=completed.source_version,
            reason=" ",
        )
    reopened = reopen_competition(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=completed.source_version,
        reason="Correct observation",
    )
    assert reopened.status == CompetitionStatus.ACTIVE
    event = CompetitionLifecycleEvent.objects.get(
        competition=c, source_version=reopened.source_version
    )
    assert event.reason == "Correct observation" and event.from_status == "completed"
    archived = archive_competition(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=reopened.source_version,
    )
    assert archived.status == CompetitionStatus.ARCHIVED
    with pytest.raises(CompetitionConflict):
        set_rules(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=archived.source_version,
            configuration=CRD_DEFAULT_RULES,
        )


def test_correction_audit_and_calendar_protection() -> None:
    c, (a, b) = league()
    item = ScoreInput(a.id, 4, 0, ScoreStatus.FINAL)
    updated = update_scores(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=c.source_version,
        scores=(item,),
    )
    change = replace(item, points_tenths=665)
    with pytest.raises(CompetitionConflict):
        update_scores(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=updated.source_version,
            scores=(change,),
        )
    with pytest.raises(CompetitionConflict):
        clear_original_calendar(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=updated.source_version,
        )
    with pytest.raises(CompetitionConflict):
        replace_original_calendar(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=updated.source_version,
            rounds=(RoundInput(1, 5, (FixtureInput(a.id, b.id),)),),
        )
    corrected = correct_scores(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=updated.source_version,
        scores=(change,),
        reason=" Provider correction ",
    )
    audit = ScoreCorrection.objects.get(competition=c)
    assert (
        audit.old_points_tenths,
        audit.new_points_tenths,
        audit.new_status,
        audit.reason,
    ) == (0, 665, "FINAL", "Provider correction")
    assert audit.source_version == corrected.source_version
    reset = correct_scores(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=corrected.source_version,
        scores=(replace(item, status=ScoreStatus.PENDING),),
        reason="Retracted",
    )
    replacement = replace_original_calendar(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=reset.source_version,
        rounds=(RoundInput(1, 5, (FixtureInput(b.id, a.id),)),),
    )
    assert replacement.source_version == reset.source_version + 1
    assert Score.objects.filter(competition=c).count() == 2
    assert (
        ScoreCorrection.objects.filter(competition=c, serie_a_matchday=4).count() == 2
    )
    delete_draft(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=replacement.source_version,
    )
    assert not ScoreCorrection.objects.filter(competition=c).exists()


def test_active_calendar_extension_and_rules() -> None:
    c, (a, b) = league()
    configure(c)
    activate_competition(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=c.source_version,
    )
    score = ScoreInput(a.id, 4, 660, ScoreStatus.FINAL)
    result = update_scores(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=version(c),
        scores=(score,),
    )
    replace_original_calendar(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=result.source_version,
        rounds=(
            RoundInput(1, 4, (FixtureInput(b.id, a.id),)),
            RoundInput(2, 7, (FixtureInput(a.id, b.id),)),
            RoundInput(3, 8, (FixtureInput(b.id, a.id),)),
        ),
    )
    snapshot = get_scores(actor_id=c.owner_id, competition_id=c.id)
    assert score in snapshot.scores and len(snapshot.scores) == 6
    custom = replace(
        CRD_DEFAULT_RULES, home_advantage_tenths=20, limit_draw_min_gap_tenths=50
    )
    rules = set_rules(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=snapshot.source_version,
        configuration=custom,
    )
    assert rules.preset == "" and rules.configuration == custom
    assert get_rules(actor_id=c.owner_id, competition_id=c.id) == rules
    assert (
        set_rules(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=rules.source_version,
            configuration=custom,
        )
        == rules
    )
    with pytest.raises(CompetitionConflict):
        confirm_score_basis(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=rules.source_version,
            confirmed=False,
        )
    with pytest.raises(CompetitionConflict):
        create_team(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=rules.source_version,
            name="C",
        )


def test_capacity_and_atomic_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    c, (a, _) = league()
    initial = update_scores(
        actor_id=c.owner_id,
        competition_id=c.id,
        expected_source_version=c.source_version,
        scores=(ScoreInput(a.id, 4, MAX_U32, ScoreStatus.FINAL),),
    )
    with pytest.raises(InvalidCompetition):
        update_scores(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=initial.source_version,
            scores=(ScoreInput(a.id, 6, 1, ScoreStatus.FINAL),),
        )
    with pytest.raises(InvalidCompetition):
        set_rules(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=initial.source_version,
            configuration=replace(
                CRD_DEFAULT_RULES, home_advantage_enabled=True, home_advantage_tenths=1
            ),
        )

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Injected audit failure")

    monkeypatch.setattr(ScoreCorrection.objects, "bulk_create", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        correct_scores(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=initial.source_version,
            scores=(ScoreInput(a.id, 4, 1, ScoreStatus.FINAL),),
            reason="Correction",
        )
    assert get_scores(actor_id=c.owner_id, competition_id=c.id) == initial
    assert not ScoreCorrection.objects.filter(competition=c).exists()


def test_nested_authorization_and_sql_constraints() -> None:
    c, (a, b) = league()
    other, (foreign, _) = league()
    with pytest.raises(CompetitionNotFound):
        get_scores(actor_id=other.owner_id, competition_id=c.id)
    with pytest.raises(InvalidCompetition):
        update_scores(
            actor_id=c.owner_id,
            competition_id=c.id,
            expected_source_version=c.source_version,
            scores=(ScoreInput(foreign.id, 4, 1, ScoreStatus.FINAL),),
        )
    row = Round.objects.get(competition=c, serie_a_matchday=4)
    with pytest.raises(IntegrityError), transaction.atomic():
        Score.objects.create(competition=c, round=row, team=foreign)
    with pytest.raises(IntegrityError), transaction.atomic():
        Score.objects.create(competition=c, round=row, team=a)
    with pytest.raises(IntegrityError), transaction.atomic():
        Score.objects.filter(round=row, team=b).update(points_tenths=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        Score.objects.filter(round=row, team=b).update(
            status="FINAL", points_tenths=MAX_U32 + 1
        )
    configure(c)
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionRules.objects.filter(competition=c).update(
            goal_thresholds_tenths=[660, 700]
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        CompetitionRules.objects.filter(competition=c).update(
            goal_thresholds_tenths=[660, 660, 740, 780, 820, 860, 900, 940]
        )


@pytest.mark.django_db(transaction=True)
def test_concurrent_score_writes_share_source_version() -> None:
    c, (a, b) = league()
    gate = Barrier(2, timeout=10)
    owner_id, competition_id, expected = c.owner_id, c.id, c.source_version

    def write(team_id: UUID) -> str:
        try:
            gate.wait()
            update_scores(
                actor_id=owner_id,
                competition_id=competition_id,
                expected_source_version=expected,
                scores=(ScoreInput(team_id, 4, 660, ScoreStatus.FINAL),),
            )
            return "success"
        except StaleSourceVersion:
            return "stale"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(write, team.id) for team in (a, b)]
        assert sorted(future.result(timeout=20) for future in outcomes) == [
            "stale",
            "success",
        ]
    assert version(c) == expected + 1
    assert Score.objects.filter(competition=c, status="FINAL").count() == 1
