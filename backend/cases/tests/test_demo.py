"""Demo data: ``cases.demo.seed_demo`` and ``manage.py seed_demo``."""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from accounts.models import Role
from audit.services import history
from cases.demo import DEMO_CASES, DEMO_PROJECT, NoAdmin, demo_owner, seed_demo
from cases.models import Case
from cases.review import review_status
from projects.models import Project
from tagging.models import TagCategory
from tagging.testing import new_workflow

pytestmark = pytest.mark.django_db


def statuses() -> dict[str, tuple[str | None, bool]]:
    out = {}
    for case in Case.objects.all():
        status = review_status(case)
        out[case.title] = (status.step.name if status.step else None, status.complete)
    return out


def test_needs_an_admin(creator):
    with pytest.raises(NoAdmin) as error:
        seed_demo()
    assert error.value.code == "no_admin"
    assert "Sign up first" in error.value.message
    assert not Project.objects.exists()


def test_owner_is_the_first_active_admin(make_user):
    gone = make_user(Role.ADMIN)
    gone.is_active = False
    gone.save()
    first = make_user(Role.ADMIN)
    make_user(Role.ADMIN)
    assert demo_owner() == first


def test_seeds_cases_at_every_point_of_the_review(admin):
    result = seed_demo()
    assert result.created and result.cases == len(DEMO_CASES)
    assert result.project.name == DEMO_PROJECT
    assert statuses() == {
        "Statin myopathy follow-up": (None, False),
        "Warfarin dosing review": ("Triage", False),
        "Clopidogrel response check": ("Clinical review", False),
        "Codeine safety review": ("Approved", True),
    }


def test_creates_the_starter_workflow_if_there_is_none(admin):
    seed_demo()
    assert TagCategory.objects.get(name="Review").projects.get().name == DEMO_PROJECT


def test_uses_an_existing_workflow(admin):
    mine = new_workflow(admin, name="Pharmacy", steps=("Check", "Sign-off"))
    result = seed_demo()
    assert result.project.workflow == mine
    assert statuses()["Codeine safety review"] == ("Sign-off", True)
    assert statuses()["Clopidogrel response check"] == ("Sign-off", True)


def test_is_idempotent(admin):
    seed_demo()
    again = seed_demo()
    assert not again.created
    assert again.cases == len(DEMO_CASES)
    assert Project.objects.count() == 1
    assert Case.objects.count() == len(DEMO_CASES)


def test_demo_moves_have_ordinary_history(admin):
    seed_demo()
    approved = Case.objects.get(title="Codeine safety review")
    actions = [e.action for e in history("case", approved.public_id)]
    assert actions.count("tagged") == 3


def test_command_reports_what_it_did(admin):
    out = StringIO()
    call_command("seed_demo", stdout=out)
    assert f'Created "{DEMO_PROJECT}" with {len(DEMO_CASES)} cases.' in out.getvalue()
    out = StringIO()
    call_command("seed_demo", stdout=out)
    assert "already exists; nothing changed" in out.getvalue()


def test_command_fails_cleanly_without_an_admin(db):
    with pytest.raises(CommandError, match="Sign up first"):
        call_command("seed_demo")
