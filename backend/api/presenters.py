"""Turn domain objects into plain JSON-ready dicts.

Small pure functions, one per shape, so every endpoint renders a record the
same way. Only public ids leave this module, never database row ids. PII
(email, admin notes, custom user fields) is included only for viewers who
may see it (``can_see_private``). Lists load tags and custom fields in bulk
(``bulk_tags`` / ``bulk_attributes``) instead of one query per row.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

from django.db.models import prefetch_related_objects

from accounts.models import Role, User, UserAvatar
from attributes.services import stored_value
from audit.models import AuditEvent
from core.entities import EntityType
from core.registry import tagging_model, value_model
from tagging.models import Tag, TagCategory

# --- values ---------------------------------------------------------------------------


def json_value(value: Any) -> Any:
    """Custom field value -> JSON. Numbers become exact decimal strings."""
    if isinstance(value, Decimal):
        text = format(value.normalize(), "f")
        return text if text != "-0" else "0"
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return value


def iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value else None


# --- references -----------------------------------------------------------------------


def user_ref(user: User | None) -> dict | None:
    if user is None:
        return None
    return {"id": user.public_id, "name": user.display_name}


def project_ref(project) -> dict | None:
    if project is None:
        return None
    return {"id": project.public_id, "name": project.name}


def workflow_ref(category: TagCategory) -> dict:
    return {"id": category.public_id, "name": category.name}


def category_ref(category: TagCategory | None) -> dict | None:
    if category is None:
        return None
    return {"id": category.public_id, "name": category.name, "exclusive": category.is_exclusive}


def tag_dict(tag: Tag) -> dict:
    return {
        "id": tag.public_id,
        "name": tag.name,
        "color": tag.color,
        "description": tag.description,
        "position": tag.position,
        "is_active": tag.is_active,
        "requires_admin": tag.requires_admin,
        "category": category_ref(tag.category),
    }


def category_dict(category: TagCategory, tags: Sequence[Tag] = ()) -> dict:
    return {
        "id": category.public_id,
        "name": category.name,
        "description": category.description,
        "exclusive": category.is_exclusive,
        "restricted": category.is_restricted,
        "applies_to_cases": category.applies_to_cases,
        "applies_to_users": category.applies_to_users,
        "applies_to_projects": category.applies_to_projects,
        "position": category.position,
        "tags": [tag_dict(t) for t in tags],
    }


def attribute_definition_dict(definition) -> dict:
    return {
        "id": definition.public_id,
        "entity_type": definition.entity_type,
        "key": definition.key,
        "label": definition.label,
        "help_text": definition.help_text,
        "data_type": definition.data_type,
        "choices": list(definition.choices or []),
        "is_required": definition.is_required,
        "is_active": definition.is_active,
        "position": definition.position,
    }


# --- bulk loaders ---------------------------------------------------------------------


def bulk_tags(entity_type: EntityType, entities: Iterable) -> dict[int, list[Tag]]:
    """{entity pk: [tags]} in one query, ordered like ``tags_for``."""
    pks = [e.pk for e in entities]
    out: dict[int, list[Tag]] = defaultdict(list)
    if not pks:
        return out
    rows = (
        tagging_model(entity_type)
        .objects.filter(entity_id__in=pks)
        .select_related("tag__category")
        .order_by("tag__category__position", "tag__position", "tag__name")
    )
    for row in rows:
        out[row.entity_id].append(row.tag)
    return out


def bulk_attributes(entity_type: EntityType, entities: Iterable) -> dict[int, dict[str, Any]]:
    """{entity pk: {key: json value}} for active fields, in one query."""
    pks = [e.pk for e in entities]
    out: dict[int, dict[str, Any]] = defaultdict(dict)
    if not pks:
        return out
    rows = (
        value_model(entity_type)
        .objects.filter(entity_id__in=pks, definition__is_active=True)
        .select_related("definition")
    )
    for row in rows:
        out[row.entity_id][row.definition.key] = json_value(stored_value(row, row.definition))
    return out


# --- cases ----------------------------------------------------------------------------


def case_dict(
    case, *, tags: Sequence[Tag], attributes: dict[str, Any], viewer: User | None = None
) -> dict:
    body = {
        "id": case.public_id,
        "title": case.title,
        "description": case.description,
        "project": project_ref(case.project),
        "assignee": user_ref(case.assignee),
        "created_by": user_ref(case.created_by),
        "created_at": iso(case.created_at),
        "updated_by": user_ref(case.updated_by),
        "updated_at": iso(case.updated_at),
        "version": case.version,
        "tags": [tag_dict(t) for t in tags],
        "attributes": attributes,
    }
    if viewer is not None:
        body["permissions"] = {
            "can_edit": viewer.has_role(Role.CREATOR),
            "can_delete": viewer.has_role(Role.ADMIN),
        }
    return body


def review_dict(status, viewer: User | None) -> dict | None:
    """A case's place in its workflow; ``can_advance`` says whether
    ``viewer`` may move it to the next step."""
    if status is None:
        return None
    may_move = viewer is not None and viewer.has_role(Role.CREATOR)
    needs_admin = status.next_needs_admin
    return {
        "workflow": workflow_ref(status.workflow),
        "step": tag_dict(status.step) if status.step else None,
        "next_step": tag_dict(status.next_step) if status.next_step else None,
        "complete": status.complete,
        "next_needs_admin": needs_admin,
        "can_advance": bool(
            status.next_step and may_move and (not needs_admin or viewer.has_role(Role.ADMIN))
        ),
    }


def case_list(cases: Sequence) -> list[dict]:
    cases = list(cases)
    prefetch_related_objects(cases, "project", "assignee", "created_by", "updated_by")
    tags = bulk_tags(EntityType.CASE, cases)
    attributes = bulk_attributes(EntityType.CASE, cases)
    return [case_dict(c, tags=tags[c.pk], attributes=attributes[c.pk]) for c in cases]


def deletion_dict(entry) -> dict:
    return {
        "case_id": entry.case_public_id,
        "deleted_by": user_ref(entry.deleted_by),
        "deleted_at": iso(entry.deleted_at),
    }


# --- users ----------------------------------------------------------------------------


def can_see_private(viewer: User, target: User) -> bool:
    """Email and custom fields: the user themself and Admins."""
    return viewer.pk == target.pk or viewer.role == Role.ADMIN


def avatar_info(avatar: UserAvatar | None) -> dict:
    return {"has_avatar": avatar is not None, "avatar_version": avatar.version if avatar else None}


def user_dict(
    user: User,
    *,
    viewer: User,
    avatar: UserAvatar | None = None,
    tags: Sequence[Tag] = (),
    attributes: dict[str, Any] | None = None,
) -> dict:
    body = {
        "id": user.public_id,
        "name": user.display_name,
        "bio": user.bio,
        "role": user.role,
        "is_active": user.is_active,
        "date_joined": iso(user.date_joined),
        **avatar_info(avatar),
        "tags": [tag_dict(t) for t in tags],
        "email": None,
        "notes": None,
        "attributes": None,
    }
    if can_see_private(viewer, user):
        body["email"] = user.email
        body["attributes"] = attributes or {}
    if viewer.role == Role.ADMIN:
        body["notes"] = user.notes
    return body


def bulk_avatars(users: Sequence[User]) -> dict[int, UserAvatar]:
    """Avatar versions without loading image bytes."""
    rows = UserAvatar.objects.filter(user_id__in=[u.pk for u in users]).only("user_id", "version")
    return {row.user_id: row for row in rows}


def user_list(users: Sequence[User], *, viewer: User) -> list[dict]:
    users = list(users)
    avatars = bulk_avatars(users)
    tags = bulk_tags(EntityType.USER, users)
    private = [u for u in users if can_see_private(viewer, u)]
    attributes = bulk_attributes(EntityType.USER, private)
    return [
        user_dict(
            u, viewer=viewer, avatar=avatars.get(u.pk), tags=tags[u.pk], attributes=attributes[u.pk]
        )
        for u in users
    ]


def me_dict(user: User, avatar: UserAvatar | None) -> dict:
    return {
        "id": user.public_id,
        "email": user.email,
        "name": user.display_name,
        "bio": user.bio,
        "role": user.role,
        "date_joined": iso(user.date_joined),
        **avatar_info(avatar),
        "permissions": {
            "can_create_cases": user.has_role(Role.CREATOR),
            "can_edit_cases": user.has_role(Role.CREATOR),
            "can_delete_cases": user.has_role(Role.ADMIN),
            "is_admin": user.has_role(Role.ADMIN),
        },
    }


# --- projects -------------------------------------------------------------------------


def project_dict(
    project,
    *,
    tags: Sequence[Tag] = (),
    attributes: dict[str, Any] | None = None,
    members: Sequence[User] | None = None,
) -> dict:
    body = {
        "id": project.public_id,
        "name": project.name,
        "description": project.description,
        "is_archived": project.is_archived,
        "workflow": workflow_ref(project.workflow),
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
        "version": project.version,
        "tags": [tag_dict(t) for t in tags],
        "attributes": attributes or {},
        "members": None,
    }
    if members is not None:
        body["members"] = [user_ref(m) for m in members]
    return body


def project_list(projects: Sequence) -> list[dict]:
    projects = list(projects)
    prefetch_related_objects(projects, "workflow")
    tags = bulk_tags(EntityType.PROJECT, projects)
    attributes = bulk_attributes(EntityType.PROJECT, projects)
    return [project_dict(p, tags=tags[p.pk], attributes=attributes[p.pk]) for p in projects]


# --- history --------------------------------------------------------------------------


def event_dict(event: AuditEvent) -> dict:
    return {
        "action": event.action,
        "actor": user_ref(event.actor),
        "occurred_at": iso(event.occurred_at),
        "version": event.entity_version,
        "changes": event.changes,
    }


# --- project board --------------------------------------------------------------------


def board_dict(board) -> dict:
    """``cases.board.Board`` as the API shape; tags and custom fields of
    every card are loaded in bulk."""
    every_case = [c for column in board.columns for c in column.cases]
    tags = bulk_tags(EntityType.CASE, every_case)
    attributes = bulk_attributes(EntityType.CASE, every_case)
    prefetch_related_objects(every_case, "created_by", "updated_by")
    return {
        "project": project_ref(board.project),
        "workflow": workflow_ref(board.workflow),
        "columns": [
            {
                "step": tag_dict(column.step) if column.step else None,
                "total": column.total,
                "cases": [
                    case_dict(c, tags=tags[c.pk], attributes=attributes[c.pk]) for c in column.cases
                ],
            }
            for column in board.columns
        ],
    }
