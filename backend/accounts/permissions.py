"""Role checks. Pure predicates plus ``require_role``, which re-reads the
actor from the database so a role change or deactivation takes effect on the
very next action, even if the caller holds a stale ``User`` object."""

from __future__ import annotations

from core.exceptions import PermissionDenied

from .models import ROLE_RANK, Role, User


def role_at_least(role: str, minimum: str) -> bool:
    return ROLE_RANK.get(role, -1) >= ROLE_RANK[minimum]


def can_read(user: User) -> bool:
    return user.has_role(Role.READER)


def can_create_cases(user: User) -> bool:
    return user.has_role(Role.CREATOR)


def can_update_cases(user: User) -> bool:
    return user.has_role(Role.CREATOR)


def can_delete_cases(user: User) -> bool:
    return user.has_role(Role.ADMIN)


def can_manage_site(user: User) -> bool:
    """Users, roles, projects, tag categories, custom field definitions."""
    return user.has_role(Role.ADMIN)


def require_role(actor: object, minimum: str) -> User:
    """Return the actor freshly loaded from the database, or raise.

    Anonymous users, unsaved objects, deactivated users and users whose
    current role is too low all get ``PermissionDenied``.
    """
    if not isinstance(actor, User) or actor.pk is None:
        raise PermissionDenied("You must be signed in.")
    fresh = (
        User.objects.filter(pk=actor.pk)
        .only("id", "public_id", "role", "is_active", "email_index")
        .first()
    )
    if fresh is None or not fresh.is_active:
        raise PermissionDenied("Your account is not active.")
    if not role_at_least(fresh.role, minimum):
        raise PermissionDenied(f"This requires the {Role(minimum).label} role.")
    return fresh
