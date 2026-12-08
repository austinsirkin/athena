"""Moving a case between the review steps of its project's workflow.

This is what dragging a card on the project board does. The step is the
case's tag from the project's workflow category; moving replaces it (the
category is exclusive) and the history records both the removed and the new
step. The move is refused when:

* the actor is a Reader (403), or the step's category is restricted and the
  actor is not an Admin (403);
* the case is not in a project, its project is archived, or the step is not
  an active step of the project's workflow (400 on ``step``);
* someone changed the case since the mover loaded it (409 ``stale_version``).
"""

from __future__ import annotations

from django.db import transaction

from accounts.models import Role, User
from accounts.permissions import require_role
from core.entities import EntityType
from core.exceptions import Conflict, ValidationFailed
from core.registry import get_entity, touch
from tagging.models import Tag
from tagging.services import _check_can_apply, attach_tag, get_tag

from .models import Case, CaseTag

STALE_MESSAGE = "This case was changed by someone else. Reload and try again."


def clean_expected_version(raw: object) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValidationFailed.for_field("expected_version", "Send the version you loaded.")
    return raw


def check_movable(case: Case) -> None:
    if case.project_id is None:
        raise ValidationFailed.for_field("step", "Add the case to a project first.")
    if case.project.is_archived:
        raise ValidationFailed.for_field("step", "This case's project is archived.")


def check_step_belongs(case: Case, step: Tag) -> None:
    if step.category_id != case.project.workflow_id:
        raise ValidationFailed.for_field(
            "step", "This step is not part of the project's review workflow."
        )
    if not step.is_active:
        raise ValidationFailed.for_field("step", "This step has been retired.")


def current_step(case: Case) -> Tag | None:
    row = (
        CaseTag.objects.filter(entity=case, tag__category_id=case.project.workflow_id)
        .select_related("tag")
        .first()
    )
    return row.tag if row else None


@transaction.atomic
def move_case_to_step(
    actor: User, case_public_id: str, step_public_id: str, *, expected_version: object
) -> Case:
    """Put the case at ``step`` of its project's workflow. Returns the case.
    Moving a case to the step it is already at changes nothing."""
    mover = require_role(actor, Role.CREATOR)
    version = clean_expected_version(expected_version)
    step = get_tag(step_public_id)
    case = get_entity(EntityType.CASE, case_public_id, for_update=True)
    if case.version != version:
        raise Conflict(STALE_MESSAGE, code="stale_version")
    check_movable(case)
    check_step_belongs(case, step)
    _check_can_apply(mover, EntityType.CASE, step)
    if current_step(case) == step:
        return case
    touch(case, mover)  # bump first so the history rows carry the new version
    attach_tag(mover, EntityType.CASE, case, step)
    return case
