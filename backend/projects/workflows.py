"""Review workflows as projects use them.

A review workflow is an exclusive tag category that applies to cases (for
example "Review" with steps "Triage" -> "Clinical review" -> "Approved").
Its tags, ordered by ``position``, are the steps, and a case is at most at
one step at a time (enforced by the database, see ``tagging.models``).

Every project names one workflow. The project board shows one column per
step, and moving a case between columns applies that step's tag.
"""

from __future__ import annotations

from core.exceptions import ValidationFailed
from core.ids import is_valid_public_id
from tagging.models import Tag, TagCategory

FIELD = "workflow"
NOT_FOUND = "No such review workflow."
NOT_A_WORKFLOW = (
    "Only a category whose tags are exclusive and used on cases can be a review workflow."
)
NO_STEPS = "This workflow has no active steps yet; add one first."


def is_workflow(category: TagCategory) -> bool:
    """True if ``category`` can serve as a review workflow."""
    return bool(category.is_exclusive and category.applies_to_cases)


def has_active_steps(category: TagCategory) -> bool:
    return Tag.objects.filter(category=category, is_active=True).exists()


def resolve_workflow(public_id: object) -> TagCategory:
    """The workflow named by ``public_id``, or ``ValidationFailed`` on the
    ``workflow`` field (it is a form field, so a bad id is a 400, not a 404)."""
    if public_id in (None, ""):
        raise ValidationFailed.for_field(FIELD, "Choose a review workflow.")
    if not is_valid_public_id(public_id, "tag_category"):
        raise ValidationFailed.for_field(FIELD, NOT_FOUND)
    category = TagCategory.objects.filter(public_id=public_id).first()
    if category is None:
        raise ValidationFailed.for_field(FIELD, NOT_FOUND)
    if not is_workflow(category):
        raise ValidationFailed.for_field(FIELD, NOT_A_WORKFLOW)
    if not has_active_steps(category):
        raise ValidationFailed.for_field(FIELD, NO_STEPS)
    return category


def is_used_by_projects(category: TagCategory) -> bool:
    return category.projects.exists()


def steps(category: TagCategory) -> list[Tag]:
    """Every step of ``category`` in board order, retired ones included."""
    return list(Tag.objects.filter(category=category).order_by("position", "name", "pk"))
