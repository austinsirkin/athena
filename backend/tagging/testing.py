"""Test helpers for building review workflows (used by tests in every app)."""

from __future__ import annotations

from .models import TagCategory
from .services import create_category, create_tag

STEP_NAMES = ("Triage", "Clinical review", "Approved")


def new_workflow(admin, *, name: str = "Review", steps=STEP_NAMES, restricted: bool = False):
    """A review workflow (exclusive category used on cases) with ``steps``."""
    category = create_category(
        admin,
        name=name,
        is_exclusive=True,
        is_restricted=restricted,
        applies_to_users=False,
        applies_to_projects=False,
    )
    for position, step in enumerate(steps):
        create_tag(admin, name=step, category_public_id=category.public_id, position=position)
    return category


def review_workflow(admin) -> TagCategory:
    """The "Review" workflow, created on first use."""
    existing = TagCategory.objects.filter(name="Review").first()
    return existing or new_workflow(admin)


def review_workflow_id(admin) -> str:
    return review_workflow(admin).public_id
