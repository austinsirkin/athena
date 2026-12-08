"""The review order every case follows through its workflow.

A review workflow's active steps, in board order, are the path a case takes.
The last step means the case is complete: reaching it is the approval.
Whichever way a case's step changes (board move, tag picker, tag API,
creating a case), these rules apply:

* **No skipping.** A case starts at the first step and moves forward one
  step at a time, so it cannot reach approval without passing through every
  review step. Moving back to any earlier step (sending a case back) is
  allowed.
* **Approval is an Admin's.** Only an Admin can move a case into the last
  step, and only from the step just before it. Admins can mark other steps
  as needing an Admin too (``Tag.requires_admin``, editable at any time on
  the review steps page); the last step always needs one.
* **Reopening is an Admin's.** Only an Admin can move a complete case out of
  the last step or clear its step.
* **Completion is durable.** A case is complete while it sits on its
  workflow's last step, so an edit to the workflow that would change which
  step is last (adding a step after it, reordering, retiring or restoring a
  step) is refused while cases sit on the old or the new last step: it
  would silently reopen approved cases, or complete cases nobody approved.
  Reopen or move those cases first; each of those moves is in their history.

Retired steps don't count as steps to pass through. The rules are
registered with ``tagging.rules`` in ``CasesConfig.ready``.
"""

from __future__ import annotations

from dataclasses import dataclass

from accounts.models import Role
from core.entities import EntityType
from core.exceptions import Conflict, PermissionDenied, ValidationFailed
from projects.workflows import is_workflow
from tagging.models import Tag
from tagging.rules import StepChange, StepOrderChange

from .models import CaseTag

APPROVE_DENIED = "Only an Admin can approve a case (move it to the last step)."
REOPEN_DENIED = "Only an Admin can reopen a completed case."


def order_key(tag: Tag) -> tuple:
    return (tag.position, tag.name, tag.pk)


def active_steps(category) -> list[Tag]:
    return sorted(Tag.objects.filter(category=category, is_active=True), key=order_key)


def final_step(steps: list[Tag]) -> Tag | None:
    return steps[-1] if steps else None


def skipped_steps(steps: list[Tag], old: Tag | None, new: Tag) -> list[Tag]:
    """Active steps strictly between ``old`` (or the start) and ``new``.
    Empty when ``new`` is the next step or an earlier one."""
    low = order_key(old) if old is not None else None
    high = order_key(new)
    return [s for s in steps if (low is None or order_key(s) > low) and order_key(s) < high]


def is_admin(actor) -> bool:
    return actor.role == Role.ADMIN


def check_no_skipping(change: StepChange, steps: list[Tag]) -> None:
    if change.new is None:
        return
    skipped = skipped_steps(steps, change.old, change.new)
    if skipped:
        names = ", ".join(f'"{s.name}"' for s in skipped)
        raise ValidationFailed.for_field(
            change.field,
            f"A case moves one step at a time; it must pass through {names} "
            f'before "{change.new.name}".',
            code="review_order",
        )


def needs_admin(step: Tag | None, final: Tag | None) -> bool:
    """True when only an Admin may move a case into ``step``."""
    return step is not None and (step == final or step.requires_admin)


def check_approval(change: StepChange, final: Tag | None) -> None:
    if not needs_admin(change.new, final) or is_admin(change.actor):
        return
    if change.new == final:
        raise PermissionDenied(APPROVE_DENIED)
    raise PermissionDenied(f'Only an Admin can move a case to "{change.new.name}".')


def check_reopen(change: StepChange, final: Tag | None) -> None:
    if final is not None and change.old == final and not is_admin(change.actor):
        raise PermissionDenied(REOPEN_DENIED)


def enforce_review_order(change: StepChange) -> None:
    """The ``tagging.rules`` rule for case workflows."""
    if change.entity_type != EntityType.CASE or not is_workflow(change.category):
        return
    steps = active_steps(change.category)
    final = final_step(steps)
    check_reopen(change, final)
    check_no_skipping(change, steps)
    check_approval(change, final)


# --- workflow edits -------------------------------------------------------------------------


def cases_on(step: Tag | None) -> int:
    """How many cases sit on ``step``."""
    return 0 if step is None else CaseTag.objects.filter(tag=step).count()


def plural_cases(count: int) -> str:
    return "1 case" if count == 1 else f"{count} cases"


def would_reopen_message(count: int, step: Tag) -> str:
    return (
        f'{plural_cases(count)} completed at "{step.name}", the last step. This change would '
        "make another step the last one and reopen them without a record. Reopen or move "
        "those cases first."
    )


def would_complete_message(count: int, step: Tag) -> str:
    return (
        f'{plural_cases(count)} at "{step.name}" would become complete without an Admin\'s '
        "approval, because this change makes it the last step. Move those cases first."
    )


def protect_completion(change: StepOrderChange) -> None:
    """The ``tagging.rules`` step order rule for case workflows: refuse a
    workflow edit that changes which step is last while cases sit on the old
    last step (they would be reopened) or on the new one (they would be
    completed without approval)."""
    if not is_workflow(change.category):
        return
    old, new = final_step(list(change.before)), final_step(list(change.after))
    if old == new:
        return
    reopened = cases_on(old)
    if reopened:
        raise Conflict(would_reopen_message(reopened, old), code="completed_cases")
    completed = cases_on(new)
    if completed:
        raise Conflict(would_complete_message(completed, new), code="completed_cases")


def is_complete(step: Tag | None, category) -> bool:
    """True when ``step`` is the last active step of ``category``."""
    return step is not None and step == final_step(active_steps(category))


# --- status ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReviewStatus:
    """Where a case stands in its project's workflow (shown on the case page)."""

    workflow: object
    step: Tag | None
    next_step: Tag | None
    complete: bool
    next_needs_admin: bool


def next_step_after(steps: list[Tag], step: Tag | None) -> Tag | None:
    later = [s for s in steps if step is None or order_key(s) > order_key(step)]
    return later[0] if later else None


def review_status(case) -> ReviewStatus | None:
    """None when the case is in no project (so it has no workflow)."""
    if case.project_id is None:
        return None
    workflow = case.project.workflow
    step = current_step_in(case, workflow)
    path = active_steps(workflow)
    final = final_step(path)
    complete = step is not None and step == final
    upcoming = None if complete else next_step_after(path, step)
    return ReviewStatus(workflow, step, upcoming, complete, needs_admin(upcoming, final))


def current_step_in(case, workflow) -> Tag | None:
    row = CaseTag.objects.filter(entity=case, tag__category=workflow).select_related("tag").first()
    return row.tag if row else None
