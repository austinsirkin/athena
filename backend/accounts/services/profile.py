"""Editing users. Users may edit their own name and bio; Admins may edit every
field of every user except the immutable public id."""

from __future__ import annotations

from collections.abc import Mapping

from django.db import IntegrityError, transaction

from audit.diff import diff_fields
from audit.models import Action
from audit.services import record_event
from core.entities import EntityType
from core.exceptions import Conflict, PermissionDenied, ValidationFailed
from core.registry import get_entity
from core.text import clean_text

from ..models import Role, User
from ..permissions import require_role
from .registration import apply_email, apply_name, clean_display_name, normalize_email
from .roles import other_active_admins_exist

BIO_MAX_LENGTH = 2000
NOTES_MAX_LENGTH = 10000
SELF_EDITABLE = frozenset({"display_name", "bio"})
ADMIN_EDITABLE = frozenset({"display_name", "bio", "email", "notes", "is_active"})


def snapshot(user: User) -> dict:
    return {
        "email": user.email,
        "display_name": user.display_name,
        "bio": user.bio,
        "notes": user.notes,
        "is_active": user.is_active,
    }


def allowed_fields(actor: User, target: User) -> frozenset[str]:
    if actor.role == Role.ADMIN:
        return ADMIN_EDITABLE
    return SELF_EDITABLE if actor.pk == target.pk else frozenset()


def apply_changes(target: User, changes: Mapping[str, object]) -> None:
    """Validate and set each field. Raises ``ValidationFailed`` on the first bad one."""
    for field, raw in changes.items():
        if field == "display_name":
            apply_name(target, clean_display_name(raw))
        elif field == "email":
            apply_email(target, normalize_email(raw))
        elif field == "bio":
            target.bio = clean_text(raw, field="bio", max_length=BIO_MAX_LENGTH, multiline=True)
        elif field == "notes":
            target.notes = clean_text(
                raw, field="notes", max_length=NOTES_MAX_LENGTH, multiline=True
            )
        elif field == "is_active":
            if not isinstance(raw, bool):
                raise ValidationFailed.for_field("is_active", "Must be true or false.")
            target.is_active = raw


@transaction.atomic
def update_user(actor: User, target_public_id: str, changes: Mapping[str, object]) -> User:
    fresh_actor = require_role(actor, Role.READER)
    target = get_entity(EntityType.USER, target_public_id, for_update=True)
    if not isinstance(changes, Mapping) or not changes:
        raise ValidationFailed("Nothing to update.")
    allowed = allowed_fields(fresh_actor, target)
    if not allowed:
        raise PermissionDenied("You can only edit your own profile.")
    unknown = set(changes) - allowed
    if unknown:
        raise PermissionDenied(f"You cannot edit: {', '.join(sorted(unknown))}.")
    if changes.get("is_active") is False and target.is_active:
        if target.pk == fresh_actor.pk:
            raise Conflict("You cannot deactivate your own account.", code="self_deactivate")
        if target.role == Role.ADMIN and not other_active_admins_exist(target):
            raise Conflict("The site must keep at least one Admin.", code="last_admin")
    before = snapshot(target)
    apply_changes(target, changes)
    changed = diff_fields(before, snapshot(target))
    if not changed:
        return target
    try:
        with transaction.atomic():
            target.save()
    except IntegrityError:
        raise Conflict("An account with this email already exists.", code="email_taken") from None
    action = Action.UPDATED
    if set(changed) == {"is_active"}:
        action = Action.REACTIVATED if target.is_active else Action.DEACTIVATED
    record_event(
        entity_type=EntityType.USER,
        entity_public_id=target.public_id,
        action=action,
        actor=fresh_actor,
        changes=changed,
    )
    return target


@transaction.atomic
def edit_user(
    actor: User,
    target_public_id: str,
    changes: Mapping[str, object],
    *,
    attributes: Mapping[str, object] | None = None,
    tags: object = None,
) -> User:
    """One save of the user edit form: profile fields, custom fields (Admin)
    and the complete tag set (Admin), all or nothing."""
    from attributes.services import set_attributes
    from tagging.services import set_tags

    if not isinstance(changes, Mapping):
        raise ValidationFailed("Nothing to update.")
    if not changes and attributes is None and tags is None:
        raise ValidationFailed("Nothing to update.")
    if changes:
        update_user(actor, target_public_id, changes)
    if attributes is not None:
        set_attributes(actor, EntityType.USER, target_public_id, attributes)
    if tags is not None:
        set_tags(actor, EntityType.USER, target_public_id, tags)
    return get_entity(EntityType.USER, target_public_id)
