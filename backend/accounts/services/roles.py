"""Changing a user's role (the Permissions page)."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from audit.models import Action
from audit.services import record_event
from core.entities import EntityType
from core.exceptions import Conflict, ValidationFailed
from core.registry import get_entity

from ..models import Role, User
from ..permissions import require_role


def parse_role(value: object) -> Role:
    try:
        return Role(value)
    except ValueError:
        raise ValidationFailed.for_field("role", "Choose Reader, Creator or Admin.") from None


def other_active_admins_exist(exclude: User) -> bool:
    """Lock every active Admin row, then check one besides ``exclude`` remains."""
    admins = list(
        User.objects.select_for_update()
        .filter(role=Role.ADMIN, is_active=True)
        .values_list("pk", flat=True)
    )
    return any(pk != exclude.pk for pk in admins)


@transaction.atomic
def change_role(actor: User, target_public_id: str, new_role: object) -> User:
    """Set ``target``'s role. Only an Admin (re-checked against the database)
    may do this, and the last active Admin can never be demoted."""
    admin = require_role(actor, Role.ADMIN)
    role = parse_role(new_role)
    target = get_entity(EntityType.USER, target_public_id, for_update=True)
    if target.role == role:
        return target
    if target.role == Role.ADMIN and not other_active_admins_exist(target):
        raise Conflict("The site must keep at least one Admin.", code="last_admin")
    old = target.role
    target.role = role
    target.role_changed_at = timezone.now()
    target.role_changed_by = admin
    target.save(update_fields=["role", "role_changed_at", "role_changed_by", "updated_at"])
    record_event(
        entity_type=EntityType.USER,
        entity_public_id=target.public_id,
        action=Action.ROLE_CHANGED,
        actor=admin,
        changes={"role": {"from": old, "to": role.value}},
    )
    return target
