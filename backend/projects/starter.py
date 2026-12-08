"""The starter review workflow a fresh installation gets.

Every project needs a review workflow, so an empty installation would make
its first Admin build one before they could file a single case. When the
first account signs up (``accounts`` runs ``on_first_admin`` hooks), this
module adds "Review": Triage -> Clinical review -> Approved, the last step
being the Admin's approval. It is an ordinary workflow: Admins can rename,
reorder, extend or replace it.
"""

from __future__ import annotations

from accounts.models import User
from tagging.models import Tag, TagCategory
from tagging.services import create_category, create_tag

from .workflows import is_workflow

STARTER_NAME = "Review"
STARTER_DESCRIPTION = "Starter review workflow. Rename, reorder or extend its steps as you need."
STARTER_STEPS = (
    ("Triage", "#7FD3F5"),
    ("Clinical review", "#10A5E7"),
    ("Approved", "#1F9D6B"),
)


def existing_workflow() -> TagCategory | None:
    """The first category that can serve as a review workflow and has an
    active step, in category order; None on a fresh installation."""
    for category in TagCategory.objects.order_by("position", "name", "pk"):
        if is_workflow(category) and Tag.objects.filter(category=category, is_active=True).exists():
            return category
    return None


def free_name(base: str = STARTER_NAME) -> str:
    """``base``, or ``base 2``, ``base 3``... if a category already has the name."""
    name, n = base, 1
    while TagCategory.objects.filter(name__iexact=name).exists():
        n += 1
        name = f"{base} {n}"
    return name


def create_starter_workflow(admin: User) -> TagCategory:
    """Create the starter workflow and its steps (Admin only)."""
    category = create_category(
        admin,
        name=free_name(),
        description=STARTER_DESCRIPTION,
        is_exclusive=True,
        applies_to_users=False,
        applies_to_projects=False,
    )
    for position, (name, color) in enumerate(STARTER_STEPS):
        create_tag(
            admin,
            name=name,
            category_public_id=category.public_id,
            color=color,
            position=position,
        )
    return category


def ensure_workflow(admin: User) -> TagCategory:
    """An existing review workflow, or the starter one if there is none."""
    return existing_workflow() or create_starter_workflow(admin)


def prepare_installation(admin: User) -> None:
    """The ``on_first_admin`` hook: make sure a review workflow exists."""
    ensure_workflow(admin)
