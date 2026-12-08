"""Step order rules: reported after a step edit, inside its transaction."""

from __future__ import annotations

import pytest

from core.exceptions import Conflict
from tagging import rules
from tagging.models import Tag
from tagging.rules import StepOrderChange
from tagging.services import active_steps_of, create_category, create_tag, update_tag
from tagging.testing import new_workflow

pytestmark = pytest.mark.django_db


@pytest.fixture
def seen():
    """Register a recording rule for one test."""
    calls: list[StepOrderChange] = []

    def record(change):
        calls.append(change)

    rules.register_order_rule(record)
    yield calls
    rules.unregister_order_rule(record)


@pytest.fixture
def refuse():
    def deny(change):
        raise Conflict("No.", code="denied")

    rules.register_order_rule(deny)
    yield deny
    rules.unregister_order_rule(deny)


def names(tags) -> list[str]:
    return [t.name for t in tags]


def test_register_is_idempotent_and_unregister_is_safe():
    def rule(change):
        return None

    rules.register_order_rule(rule)
    rules.register_order_rule(rule)
    assert rules.registered_order_rules().count(rule) == 1
    rules.unregister_order_rule(rule)
    rules.unregister_order_rule(rule)
    assert rule not in rules.registered_order_rules()


def test_check_order_skips_rules_when_nothing_changed(admin, seen):
    category = new_workflow(admin, name="Flow")
    same = active_steps_of(category)
    seen.clear()
    rules.check_order(StepOrderChange(admin, category, same, same))
    assert seen == []


def test_adding_a_step_reports_before_and_after(admin, seen):
    category = new_workflow(admin, name="Flow")
    seen.clear()
    create_tag(admin, name="Closed", category_public_id=category.public_id)
    assert len(seen) == 1
    assert names(seen[0].before) == ["Triage", "Clinical review", "Approved"]
    assert names(seen[0].after) == ["Triage", "Clinical review", "Approved", "Closed"]
    assert seen[0].actor == admin
    assert seen[0].category == category


def test_reordering_and_retiring_are_reported(admin, seen):
    category = new_workflow(admin, name="Flow")
    triage = Tag.objects.get(category=category, name="Triage")
    seen.clear()
    update_tag(admin, triage.public_id, {"position": 9})
    update_tag(admin, triage.public_id, {"is_active": False})
    assert names(seen[0].after) == ["Clinical review", "Approved", "Triage"]
    assert names(seen[1].after) == ["Clinical review", "Approved"]


def test_edits_that_keep_the_order_are_not_reported(admin, seen):
    category = new_workflow(admin, name="Flow")
    triage = Tag.objects.get(category=category, name="Triage")
    seen.clear()
    update_tag(admin, triage.public_id, {"color": "#123456", "requires_admin": True})
    assert seen == []


def test_free_tags_are_not_reported(admin, seen):
    create_tag(admin, name="Urgent")
    assert seen == []


def test_a_refusing_rule_undoes_a_new_step(admin, refuse):
    category = create_category(admin, name="Flow", is_exclusive=True)
    with pytest.raises(Conflict):
        create_tag(admin, name="Triage", category_public_id=category.public_id)
    assert not Tag.objects.filter(name="Triage").exists()


def test_a_refusing_rule_undoes_a_reorder(admin):
    category = new_workflow(admin, name="Flow")
    triage = Tag.objects.get(category=category, name="Triage")

    def deny(change):
        raise Conflict("No.", code="denied")

    rules.register_order_rule(deny)
    try:
        with pytest.raises(Conflict):
            update_tag(admin, triage.public_id, {"position": 9, "name": "First look"})
    finally:
        rules.unregister_order_rule(deny)
    triage.refresh_from_db()
    assert (triage.position, triage.name) == (0, "Triage")


def test_active_steps_of_orders_by_position_then_name(admin):
    category = create_category(admin, name="Flow", is_exclusive=True)
    for name, position in (("b", 1), ("a", 1), ("z", 0)):
        create_tag(admin, name=name, category_public_id=category.public_id, position=position)
    assert names(active_steps_of(category)) == ["z", "a", "b"]
    assert active_steps_of(None) == ()
