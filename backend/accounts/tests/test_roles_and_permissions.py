import pytest

from accounts import permissions
from accounts.models import Role, User
from accounts.services.roles import change_role
from audit.models import Action, AuditEvent
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed

pytestmark = pytest.mark.django_db


def test_admin_changes_role_and_it_is_audited(admin, reader):
    updated = change_role(admin, reader.public_id, "creator")
    assert updated.role == Role.CREATOR
    assert updated.role_changed_by_id == admin.pk and updated.role_changed_at
    event = AuditEvent.objects.get(entity_public_id=reader.public_id, action=Action.ROLE_CHANGED)
    assert event.actor_id == admin.pk
    assert event.changes == {"role": {"from": "reader", "to": "creator"}}


@pytest.mark.parametrize("actor_role", [Role.READER, Role.CREATOR])
def test_non_admins_cannot_change_roles(make_user, actor_role, reader):
    actor = make_user(actor_role)
    with pytest.raises(PermissionDenied):
        change_role(actor, reader.public_id, "admin")
    reader.refresh_from_db()
    assert reader.role == Role.READER


def test_admin_check_uses_the_database_not_the_stale_object(admin, make_user, reader):
    other_admin = make_user(Role.ADMIN)
    change_role(other_admin, admin.public_id, "reader")
    assert admin.role == Role.ADMIN  # stale in-memory object still says admin
    with pytest.raises(PermissionDenied):
        change_role(admin, reader.public_id, "admin")


def test_deactivated_admin_cannot_act(admin, make_user, reader):
    make_user(Role.ADMIN)
    User.objects.filter(pk=admin.pk).update(is_active=False)
    with pytest.raises(PermissionDenied, match="not active"):
        change_role(admin, reader.public_id, "creator")


@pytest.mark.parametrize("actor", [None, "admin", object()])
def test_anonymous_or_bogus_actors_are_refused(actor, reader):
    with pytest.raises(PermissionDenied):
        change_role(actor, reader.public_id, "creator")


def test_unsaved_user_is_refused(reader):
    with pytest.raises(PermissionDenied):
        change_role(User(role=Role.ADMIN), reader.public_id, "creator")


def test_last_admin_cannot_be_demoted(admin):
    with pytest.raises(Conflict) as exc:
        change_role(admin, admin.public_id, "reader")
    assert exc.value.code == "last_admin"


def test_admin_can_step_down_when_another_admin_exists(admin, make_user):
    make_user(Role.ADMIN)
    assert change_role(admin, admin.public_id, "creator").role == Role.CREATOR


def test_inactive_admins_do_not_count_toward_the_minimum(admin, make_user):
    other = make_user(Role.ADMIN)
    User.objects.filter(pk=other.pk).update(is_active=False)
    with pytest.raises(Conflict):
        change_role(admin, admin.public_id, "reader")


@pytest.mark.parametrize("role", ["owner", "", None, 3, "ADMIN"])
def test_invalid_roles_are_rejected(admin, reader, role):
    with pytest.raises(ValidationFailed):
        change_role(admin, reader.public_id, role)


@pytest.mark.parametrize("target", ["U0000000000", "nonsense", "", None, "C0000000000"])
def test_unknown_targets_are_not_found(admin, target):
    with pytest.raises(NotFound):
        change_role(admin, target, "creator")


def test_same_role_is_a_no_op(admin, reader):
    change_role(admin, reader.public_id, "reader")
    assert not AuditEvent.objects.filter(action=Action.ROLE_CHANGED).exists()


@pytest.mark.parametrize(
    "role,read,create,update,delete,manage",
    [
        (Role.READER, True, False, False, False, False),
        (Role.CREATOR, True, True, True, False, False),
        (Role.ADMIN, True, True, True, True, True),
    ],
)
def test_permission_matrix(make_user, role, read, create, update, delete, manage):
    user = make_user(role)
    assert permissions.can_read(user) is read
    assert permissions.can_create_cases(user) is create
    assert permissions.can_update_cases(user) is update
    assert permissions.can_delete_cases(user) is delete
    assert permissions.can_manage_site(user) is manage


def test_inactive_users_have_no_permissions(make_user):
    user = make_user(Role.ADMIN, is_active=False)
    assert not permissions.can_read(user)
    assert not user.is_admin
