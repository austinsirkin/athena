import pytest
from django.db import IntegrityError, transaction

from audit.models import Action, AuditEvent
from cases.models import CaseTag
from cases.services import create_case
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from projects.services import create_project
from tagging import services as tags
from tagging.testing import review_workflow_id

pytestmark = pytest.mark.django_db


@pytest.fixture
def review(admin):
    """An Admin-defined, exclusive workflow category with ordered steps."""
    category = tags.create_category(admin, name="Review", is_exclusive=True, is_restricted=False)
    steps = [
        tags.create_tag(admin, name=n, category_public_id=category.public_id, position=i)
        for i, n in enumerate(["Triage", "Clinical review", "Approved"])
    ]
    return category, steps


@pytest.fixture
def case(creator):
    return create_case(creator, title="Chest pain follow-up")


def case_tag_names(case):
    return [t.name for t in tags.tags_for("case", case)]


# --- categories -----------------------------------------------------------------------


def test_only_admins_manage_categories(creator, admin):
    with pytest.raises(PermissionDenied):
        tags.create_category(creator, name="Review")
    category = tags.create_category(admin, name="Review")
    with pytest.raises(PermissionDenied):
        tags.update_category(creator, category.public_id, {"name": "x"})


def test_category_names_are_unique_case_insensitively(admin):
    tags.create_category(admin, name="Review")
    with pytest.raises(Conflict):
        tags.create_category(admin, name="REVIEW")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": ""},
        {"name": "x" * 61},
        {"name": "ok", "is_exclusive": "yes"},
        {"name": "ok", "bogus": 1},
    ],
)
def test_category_validation(admin, kwargs):
    with pytest.raises(ValidationFailed):
        tags.create_category(admin, **kwargs)


def test_admins_rename_review_steps(admin, review):
    _, steps = review
    renamed = tags.update_tag(
        admin, steps[1].public_id, {"name": "Doctor review", "color": "#0b7a75"}
    )
    assert renamed.name == "Doctor review" and renamed.color == "#0B7A75"


@pytest.mark.parametrize(
    "changes",
    [{"color": "red"}, {"position": -1}, {"position": True}, {"category": None}, {"name": ""}],
)
def test_tag_update_validation(admin, review, changes):
    with pytest.raises(ValidationFailed):
        tags.update_tag(admin, review[1][0].public_id, changes)


# --- tags -----------------------------------------------------------------------------


def test_creators_can_make_plain_labels(creator):
    tag = tags.create_tag(creator, name="Urgent")
    assert tag.category is None and tag.public_id.startswith("T")


def test_readers_cannot_make_tags(reader):
    with pytest.raises(PermissionDenied):
        tags.create_tag(reader, name="Urgent")


def test_tag_names_unique_per_category_case_insensitively(admin, review):
    category, _ = review
    tags.create_tag(admin, name="Urgent")
    with pytest.raises(Conflict):
        tags.create_tag(admin, name="urgent")
    with pytest.raises(Conflict):
        tags.create_tag(admin, name="TRIAGE", category_public_id=category.public_id)
    # same name in a different category is fine
    tags.create_tag(admin, name="Urgent", category_public_id=category.public_id)


def test_restricted_categories_are_admin_only(admin, creator, case):
    category = tags.create_category(admin, name="Compliance", is_restricted=True)
    with pytest.raises(PermissionDenied):
        tags.create_tag(creator, name="Audit hold", category_public_id=category.public_id)
    tag = tags.create_tag(admin, name="Audit hold", category_public_id=category.public_id)
    with pytest.raises(PermissionDenied):
        tags.apply_tag(creator, "case", case.public_id, tag.public_id)
    tags.apply_tag(admin, "case", case.public_id, tag.public_id)
    with pytest.raises(PermissionDenied):
        tags.remove_tag(creator, "case", case.public_id, tag.public_id)


# --- applying -------------------------------------------------------------------------


def test_apply_and_remove_tag_bumps_version_and_audits(creator, case):
    tag = tags.create_tag(creator, name="Urgent")
    assert tags.apply_tag(creator, "case", case.public_id, tag.public_id) is True
    assert tags.apply_tag(creator, "case", case.public_id, tag.public_id) is False  # idempotent
    case.refresh_from_db()
    assert case.version == 2 and case_tag_names(case) == ["Urgent"]
    assert tags.remove_tag(creator, "case", case.public_id, tag.public_id) is True
    assert tags.remove_tag(creator, "case", case.public_id, tag.public_id) is False
    case.refresh_from_db()
    assert case.version == 3 and case_tag_names(case) == []
    actions = list(
        AuditEvent.objects.filter(entity_public_id=case.public_id)
        .order_by("id")
        .values_list("action", "entity_version")
    )
    assert actions == [(Action.CREATED, 1), (Action.TAGGED, 2), (Action.UNTAGGED, 3)]


def test_readers_cannot_tag_cases(reader, creator, case):
    tag = tags.create_tag(creator, name="Urgent")
    with pytest.raises(PermissionDenied):
        tags.apply_tag(reader, "case", case.public_id, tag.public_id)


def test_users_and_projects_are_tagged_by_admins_only(admin, creator, reader):
    tag = tags.create_tag(admin, name="On call")
    project = create_project(admin, workflow=review_workflow_id(admin), name="Cardiology")
    with pytest.raises(PermissionDenied):
        tags.apply_tag(creator, "user", reader.public_id, tag.public_id)
    assert tags.apply_tag(admin, "user", reader.public_id, tag.public_id)
    assert tags.apply_tag(admin, "project", project.public_id, tag.public_id)
    assert [t.name for t in tags.tags_for("user", reader)] == ["On call"]


def test_exclusive_category_moves_between_steps(admin, creator, review, case):
    _, (triage, clinical, approved) = review
    tags.apply_tag(creator, "case", case.public_id, triage.public_id)
    tags.apply_tag(creator, "case", case.public_id, clinical.public_id)
    assert case_tag_names(case) == ["Clinical review"]
    tags.apply_tag(admin, "case", case.public_id, approved.public_id)
    assert case_tag_names(case) == ["Approved"]
    actions = list(
        AuditEvent.objects.filter(
            entity_public_id=case.public_id, action__in=["tagged", "untagged"]
        )
        .order_by("id")
        .values_list("action", flat=True)
    )
    assert actions == ["tagged", "untagged", "tagged", "untagged", "tagged"]


def test_database_refuses_two_tags_from_one_exclusive_category(creator, review, case):
    category, (triage, clinical, _) = review
    CaseTag.objects.create(entity=case, tag=triage, exclusive_category=category, tagged_by=creator)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            CaseTag.objects.create(
                entity=case, tag=clinical, exclusive_category=category, tagged_by=creator
            )


def test_non_exclusive_category_allows_many(admin, creator, case):
    category = tags.create_category(admin, name="Specialty")
    a = tags.create_tag(admin, name="Cardio", category_public_id=category.public_id)
    b = tags.create_tag(admin, name="Neuro", category_public_id=category.public_id)
    tags.apply_tag(creator, "case", case.public_id, a.public_id)
    tags.apply_tag(creator, "case", case.public_id, b.public_id)
    assert case_tag_names(case) == ["Cardio", "Neuro"]


def test_making_a_category_exclusive_refuses_when_records_violate_it(admin, creator, case):
    category = tags.create_category(admin, name="Specialty")
    a = tags.create_tag(admin, name="Cardio", category_public_id=category.public_id)
    b = tags.create_tag(admin, name="Neuro", category_public_id=category.public_id)
    tags.apply_tag(creator, "case", case.public_id, a.public_id)
    tags.apply_tag(creator, "case", case.public_id, b.public_id)
    with pytest.raises(Conflict) as exc:
        tags.update_category(admin, category.public_id, {"is_exclusive": True})
    assert exc.value.code == "exclusive_violation"
    tags.remove_tag(creator, "case", case.public_id, b.public_id)
    tags.update_category(admin, category.public_id, {"is_exclusive": True})
    assert CaseTag.objects.get(entity=case).exclusive_category_id == category.pk
    tags.update_category(admin, category.public_id, {"is_exclusive": False})
    assert CaseTag.objects.get(entity=case).exclusive_category_id is None


def test_retired_tags_cannot_be_applied(admin, creator, case):
    tag = tags.create_tag(admin, name="Old")
    tags.update_tag(admin, tag.public_id, {"is_active": False})
    with pytest.raises(ValidationFailed, match="retired"):
        tags.apply_tag(creator, "case", case.public_id, tag.public_id)


def test_category_scope_is_enforced(admin, reader):
    category = tags.create_category(admin, name="Case only", applies_to_users=False)
    tag = tags.create_tag(admin, name="x", category_public_id=category.public_id)
    with pytest.raises(ValidationFailed, match="cannot be used on a user"):
        tags.apply_tag(admin, "user", reader.public_id, tag.public_id)


@pytest.mark.parametrize(
    "entity_type,entity_id,tag_id,error",
    [
        ("case", "C0000000000", None, NotFound),
        ("case", None, "T0000000000", NotFound),
        ("invoice", None, None, ValidationFailed),
        ("case", None, "not-a-tag", NotFound),
    ],
)
def test_bad_references(creator, case, entity_type, entity_id, tag_id, error):
    tag = tags.create_tag(creator, name="Urgent")
    with pytest.raises(error):
        tags.apply_tag(creator, entity_type, entity_id or case.public_id, tag_id or tag.public_id)


def test_search_tags(admin, review):
    tags.create_tag(admin, name="Urgent")
    tags.create_tag(admin, name="Non-urgent")
    retired = tags.create_tag(admin, name="Urgent old")
    tags.update_tag(admin, retired.public_id, {"is_active": False})
    assert [t.name for t in tags.search_tags("urg")] == ["Urgent", "Non-urgent"]
    assert [t.name for t in tags.search_tags("tri", entity_type="case")] == ["Triage"]
    assert tags.search_tags("%") == []
    assert len(tags.search_tags("")) == 5


def test_new_steps_go_after_the_last_one_by_default(admin):
    flow = tags.create_category(admin, name="Flow", is_exclusive=True)
    made = [tags.create_tag(admin, name=n, category_public_id=flow.public_id) for n in "CBA"]
    assert [t.position for t in made] == [0, 1, 2]
    pinned = tags.create_tag(admin, name="Z", category_public_id=flow.public_id, position=0)
    assert pinned.position == 0
    assert tags.create_tag(admin, name="free").position == 0
    assert tags.next_position(None) == 0
