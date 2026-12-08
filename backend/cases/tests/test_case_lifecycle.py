import pytest

from attributes.services import define_attribute
from audit.models import Action, AuditEvent
from cases import services
from cases.models import Case, CaseAttributeValue, CaseDeletionLog, CaseTag
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from projects.services import create_project, update_project
from tagging.services import create_tag
from tagging.testing import review_workflow_id

pytestmark = pytest.mark.django_db


@pytest.fixture
def project(admin):
    return create_project(admin, workflow=review_workflow_id(admin), name="Cardiology")


# --- create ---------------------------------------------------------------------------


def test_creator_creates_a_case_with_everything(admin, creator, reader, project):
    define_attribute(admin, entity_type="case", key="priority", label="P", data_type="text")
    tag = create_tag(creator, name="Urgent")
    case = services.create_case(
        creator,
        title="  Chest   pain ",
        description="Patient reports\nintermittent pain.",
        project=project.public_id,
        assignee=reader.public_id,
        attributes={"priority": "High"},
        tags=[tag.public_id, tag.public_id],
    )
    assert case.public_id.startswith("C") and case.version == 1
    assert case.title == "Chest pain"
    assert (case.created_by, case.updated_by, case.assignee, case.project) == (
        creator,
        creator,
        reader,
        project,
    )
    assert case.created_at and case.updated_at
    detail = services.case_detail(case.public_id)
    assert detail["attributes"] == {"priority": "High"}
    assert [t.name for t in detail["tags"]] == ["Urgent"]
    created = AuditEvent.objects.get(entity_public_id=case.public_id, action=Action.CREATED)
    assert created.actor == creator
    assert created.changes["title"] == {"from": None, "to": "Chest pain"}
    assert created.changes["assignee"]["to"] == reader.public_id


def test_readers_cannot_create(reader):
    with pytest.raises(PermissionDenied):
        services.create_case(reader, title="x")
    assert not Case.objects.exists()


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"title": ""}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"title": None}, "title"),
        ({"title": "ok", "description": "x" * 20001}, "description"),
    ],
)
def test_field_validation(creator, kwargs, field):
    with pytest.raises(ValidationFailed) as exc:
        services.create_case(creator, **kwargs)
    assert field in exc.value.field_errors


@pytest.mark.parametrize(
    "ref", [{"project": "P0000000000"}, {"assignee": "U0000000000"}, {"tags": ["T0000000000"]}]
)
def test_unknown_references(creator, ref):
    with pytest.raises(NotFound):
        services.create_case(creator, title="x", **ref)
    assert not Case.objects.exists()


def test_archived_project_and_inactive_assignee_are_refused(admin, creator, make_user, project):
    update_project(admin, project.public_id, {"is_archived": True})
    with pytest.raises(ValidationFailed, match="archived"):
        services.create_case(creator, title="x", project=project.public_id)
    gone = make_user(is_active=False)
    with pytest.raises(ValidationFailed, match="deactivated"):
        services.create_case(creator, title="x", assignee=gone.public_id)


def test_failure_after_partial_work_rolls_back(admin, creator):
    define_attribute(admin, entity_type="case", key="n", label="N", data_type="number")
    with pytest.raises(ValidationFailed):
        services.create_case(creator, title="x", attributes={"n": "not a number"})
    assert not Case.objects.exists()
    assert not AuditEvent.objects.filter(entity_type="case").exists()


def test_too_many_tags(creator):
    with pytest.raises(ValidationFailed):
        services.create_case(creator, title="x", tags=[f"T{n:010d}" for n in range(51)])


# --- update ---------------------------------------------------------------------------


def test_update_tracks_who_when_version_and_diff(creator, make_user, project):
    case = services.create_case(creator, title="Before")
    editor = make_user("creator")
    updated = services.update_case(
        editor, case.public_id, {"title": "After", "project": project.public_id}, expected_version=1
    )
    assert updated.version == 2 and updated.updated_by == editor and updated.created_by == creator
    assert updated.updated_at > case.updated_at
    event = AuditEvent.objects.get(entity_public_id=case.public_id, action=Action.UPDATED)
    assert event.entity_version == 2 and event.actor == editor
    assert event.changes == {
        "title": {"from": "Before", "to": "After"},
        "project": {"from": None, "to": project.public_id},
    }


def test_stale_edit_is_refused(creator):
    case = services.create_case(creator, title="v1")
    services.update_case(creator, case.public_id, {"title": "v2"}, expected_version=1)
    with pytest.raises(Conflict):
        services.update_case(creator, case.public_id, {"title": "v3"}, expected_version=1)
    assert Case.objects.get(pk=case.pk).title == "v2"


def test_no_op_update_changes_nothing(creator):
    case = services.create_case(creator, title="Same")
    assert services.update_case(creator, case.public_id, {"title": "Same"}).version == 1
    assert AuditEvent.objects.filter(entity_public_id=case.public_id).count() == 1


@pytest.mark.parametrize(
    "changes",
    [{}, None, {"public_id": "C0000000000"}, {"created_by": "x"}, {"version": 9}, {"title": ""}],
)
def test_invalid_updates(creator, changes):
    case = services.create_case(creator, title="x")
    with pytest.raises(ValidationFailed):
        services.update_case(creator, case.public_id, changes)


def test_readers_cannot_update(creator, reader):
    case = services.create_case(creator, title="x")
    with pytest.raises(PermissionDenied):
        services.update_case(reader, case.public_id, {"title": "y"})


def test_clearing_project_and_assignee(creator, reader, project):
    case = services.create_case(
        creator, title="x", project=project.public_id, assignee=reader.public_id
    )
    updated = services.update_case(creator, case.public_id, {"project": None, "assignee": ""})
    assert updated.project is None and updated.assignee is None


# --- delete ---------------------------------------------------------------------------


def test_admin_delete_logs_and_keeps_history(admin, creator):
    tag = create_tag(admin, name="Urgent")
    define_attribute(admin, entity_type="case", key="k", label="K", data_type="text")
    case = services.create_case(
        creator, title="Doomed", tags=[tag.public_id], attributes={"k": "v"}
    )
    log = services.delete_case(admin, case.public_id)
    assert (log.case_public_id, log.deleted_by, log.deleted_by_public_id) == (
        case.public_id,
        admin,
        admin.public_id,
    )
    assert log.deleted_at is not None
    assert not Case.objects.filter(pk=case.pk).exists()
    assert not CaseTag.objects.exists() and not CaseAttributeValue.objects.exists()
    actions = [e.action for e in services.case_history(case.public_id)]
    assert actions[0] == Action.DELETED and Action.CREATED in actions
    with pytest.raises(NotFound):
        services.get_case(case.public_id)


@pytest.mark.parametrize("role_fixture", ["creator", "reader"])
def test_only_admins_delete(request, creator, role_fixture):
    case = services.create_case(creator, title="x")
    with pytest.raises(PermissionDenied):
        services.delete_case(request.getfixturevalue(role_fixture), case.public_id)
    assert Case.objects.filter(pk=case.pk).exists() and not CaseDeletionLog.objects.exists()


def test_delete_with_stale_version_or_twice(admin):
    case = services.create_case(admin, title="x")
    with pytest.raises(Conflict):
        services.delete_case(admin, case.public_id, expected_version=99)
    services.delete_case(admin, case.public_id)
    with pytest.raises(NotFound):
        services.delete_case(admin, case.public_id)
    assert CaseDeletionLog.objects.count() == 1


def test_history_limit_is_clamped(creator):
    case = services.create_case(creator, title="x")
    for n in range(3):
        services.update_case(creator, case.public_id, {"title": f"t{n}"})
    assert len(services.case_history(case.public_id, limit=2)) == 2
    assert len(services.case_history(case.public_id, limit=0)) == 1
