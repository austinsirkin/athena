"""Demo data: one project with cases at every point of the review.

``manage.py seed_demo`` (``make demo``) calls ``seed_demo`` so a reviewer can
see the whole workflow straight after signing up. Everything goes through the
normal service functions, so the demo cases obey the review order and have
ordinary history. The data is invented; no real patient data.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction

from accounts.models import Role, User
from core.exceptions import Conflict
from projects.models import Project
from projects.services import create_project
from projects.starter import ensure_workflow

from .review import active_steps
from .services import create_case
from .workflow import move_case_to_step

DEMO_PROJECT = "Demo: Pharmacogenomics"
DEMO_DESCRIPTION = "Invented cases for trying the review workflow. Safe to delete."
# (title, description, how many steps along the workflow: 0 = no step yet)
DEMO_CASES = (
    ("Statin myopathy follow-up", "SLCO1B1 result to review before the next refill.", 0),
    ("Warfarin dosing review", "CYP2C9/VKORC1 result needs a dosing recommendation.", 1),
    ("Clopidogrel response check", "CYP2C19 poor metaboliser; consider an alternative.", 2),
    ("Codeine safety review", "CYP2D6 ultrarapid metaboliser; recommendation approved.", 3),
)


class NoAdmin(Conflict):
    """The installation has no active Admin to own the demo data."""

    code = "no_admin"


@dataclass(frozen=True)
class DemoResult:
    project: Project
    created: bool
    cases: int


def demo_owner() -> User:
    """The first active Admin, who creates and approves the demo data."""
    admin = User.objects.filter(role=Role.ADMIN, is_active=True).order_by("pk").first()
    if admin is None:
        raise NoAdmin("Sign up first: the first account becomes the Admin. Then seed the demo.")
    return admin


def existing_demo() -> Project | None:
    return Project.objects.filter(name=DEMO_PROJECT).first()


def walk(admin: User, case, steps_along: int, steps: list) -> None:
    """Move ``case`` one step at a time through the first ``steps_along`` steps."""
    for step in steps[:steps_along]:
        case.refresh_from_db()
        move_case_to_step(admin, case.public_id, step.public_id, expected_version=case.version)


@transaction.atomic
def seed_demo() -> DemoResult:
    """Create the demo project and its cases once; later calls change nothing."""
    existing = existing_demo()
    if existing is not None:
        return DemoResult(existing, False, existing.cases.count())
    admin = demo_owner()
    workflow = ensure_workflow(admin)
    project = create_project(
        admin, name=DEMO_PROJECT, workflow=workflow.public_id, description=DEMO_DESCRIPTION
    )
    steps = active_steps(workflow)
    for title, description, steps_along in DEMO_CASES:
        case = create_case(
            admin,
            title=title,
            description=description,
            project=project.public_id,
            assignee=admin.public_id,
        )
        walk(admin, case, min(steps_along, len(steps)), steps)
    return DemoResult(project, True, len(DEMO_CASES))
