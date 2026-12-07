"""Creating, reading, updating and deleting cases.

Every write records who and when on the case itself (``created_by/at``,
``updated_by/at``), bumps ``version`` and appends an audit event with a
field-level diff. Deleting a case writes the separate deletion log.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from django.db import transaction

from accounts.models import Role, User
from accounts.permissions import require_role
from attributes.services import read_values, write_values
from audit.diff import diff_fields
from audit.models import Action
from audit.services import history, record_event
from core.entities import EntityType
from core.exceptions import Conflict, ValidationFailed
from core.registry import get_entity
from core.text import clean_text
from tagging.services import _check_can_apply, attach_tag, get_tag, set_tags

from .models import DESCRIPTION_MAX_LENGTH, TITLE_MAX_LENGTH, Case, CaseDeletionLog

CORE_FIELDS = ("title", "description", "project", "assignee")
MAX_TAGS_ON_CREATE = 50
STALE_MESSAGE = "This case was changed by someone else. Reload and try again."


# --- field helpers --------------------------------------------------------------------


def clean_title(raw: object) -> str:
    return clean_text(raw, field="title", max_length=TITLE_MAX_LENGTH, required=True)


def clean_description(raw: object) -> str:
    return clean_text(raw, field="description", max_length=DESCRIPTION_MAX_LENGTH, multiline=True)


def resolve_project(public_id: object):
    """``None`` clears; archived projects cannot receive cases."""
    if public_id in (None, ""):
        return None
    project = get_entity(EntityType.PROJECT, public_id)
    if project.is_archived:
        raise ValidationFailed.for_field("project", "This project is archived.")
    return project


def resolve_assignee(public_id: object) -> User | None:
    if public_id in (None, ""):
        return None
    user = get_entity(EntityType.USER, public_id)
    if not user.is_active:
        raise ValidationFailed.for_field("assignee", "This user is deactivated.")
    return user


def snapshot(case: Case) -> dict[str, Any]:
    """Audit-friendly view of the core fields (public ids, not row ids)."""
    return {
        "title": case.title,
        "description": case.description,
        "project": case.project.public_id if case.project_id else None,
        "assignee": case.assignee.public_id if case.assignee_id else None,
    }


def apply_core_changes(case: Case, changes: Mapping[str, object]) -> None:
    if "title" in changes:
        case.title = clean_title(changes["title"])
    if "description" in changes:
        case.description = clean_description(changes["description"])
    if "project" in changes:
        case.project = resolve_project(changes["project"])
    if "assignee" in changes:
        case.assignee = resolve_assignee(changes["assignee"])


# --- commands ----------------------------------------------------------------------------


@transaction.atomic
def create_case(
    actor: User,
    *,
    title: object,
    description: object = "",
    project: object = None,
    assignee: object = None,
    attributes: Mapping[str, Any] | None = None,
    tags: Iterable[str] = (),
) -> Case:
    """Creator or Admin. ``project``/``assignee``/``tags`` are public ids."""
    creator = require_role(actor, Role.CREATOR)
    case = Case(created_by=creator, updated_by=creator)
    apply_core_changes(
        case,
        {"title": title, "description": description, "project": project, "assignee": assignee},
    )
    tag_ids = list(dict.fromkeys(tags or ()))
    if len(tag_ids) > MAX_TAGS_ON_CREATE:
        raise ValidationFailed.for_field("tags", f"At most {MAX_TAGS_ON_CREATE} tags.")
    resolved_tags = [get_tag(t) for t in tag_ids]
    for tag in resolved_tags:
        _check_can_apply(creator, EntityType.CASE, tag)
    case.save()
    attr_changes = write_values(creator, EntityType.CASE, case, attributes or {}, creating=True)
    record_event(
        entity_type=EntityType.CASE,
        entity_public_id=case.public_id,
        action=Action.CREATED,
        actor=creator,
        entity_version=case.version,
        changes={**diff_fields({}, snapshot(case)), "attributes": attr_changes},
    )
    for tag in resolved_tags:
        attach_tag(creator, EntityType.CASE, case, tag)
    return case


@transaction.atomic
def update_case(
    actor: User,
    public_id: str,
    changes: Mapping[str, object],
    *,
    expected_version: int | None = None,
) -> Case:
    """Creator or Admin. Pass ``expected_version`` (the version the editor
    loaded) to refuse the save if someone else changed the case meanwhile."""
    editor = require_role(actor, Role.CREATOR)
    case = get_entity(EntityType.CASE, public_id, for_update=True)
    if expected_version is not None and case.version != expected_version:
        raise Conflict(STALE_MESSAGE, code="stale_version")
    if not isinstance(changes, Mapping) or not changes:
        raise ValidationFailed("Nothing to update.")
    unknown = set(changes) - set(CORE_FIELDS) - {"attributes"}
    if unknown:
        raise ValidationFailed(
            "Unknown fields.", field_errors={k: ["Cannot be changed."] for k in sorted(unknown)}
        )
    before = snapshot(case)
    apply_core_changes(case, changes)
    diff = diff_fields(before, snapshot(case))
    attr_changes = write_values(editor, EntityType.CASE, case, changes.get("attributes") or {})
    if attr_changes:
        diff["attributes"] = attr_changes
    if not diff:
        return case
    case.version += 1
    case.updated_by = editor
    case.save()
    record_event(
        entity_type=EntityType.CASE,
        entity_public_id=case.public_id,
        action=Action.UPDATED,
        actor=editor,
        entity_version=case.version,
        changes=diff,
    )
    return case


@transaction.atomic
def delete_case(
    actor: User, public_id: str, *, expected_version: int | None = None
) -> CaseDeletionLog:
    """Admin only. Removes the case, its tags and custom field values; keeps
    its audit history and writes the deletion log (case id, who, when)."""
    admin = require_role(actor, Role.ADMIN)
    case = get_entity(EntityType.CASE, public_id, for_update=True)
    if expected_version is not None and case.version != expected_version:
        raise Conflict(STALE_MESSAGE, code="stale_version")
    log = CaseDeletionLog.objects.create(
        case_public_id=case.public_id, deleted_by=admin, deleted_by_public_id=admin.public_id
    )
    record_event(
        entity_type=EntityType.CASE,
        entity_public_id=case.public_id,
        action=Action.DELETED,
        actor=admin,
        entity_version=case.version,
        changes={"title": case.title},
    )
    case.delete()
    return log


@transaction.atomic
def edit_case(
    actor: User,
    public_id: str,
    changes: Mapping[str, object],
    *,
    tags: object = None,
    expected_version: int | None = None,
) -> Case:
    """One save of the case edit form: core fields, custom fields and the
    complete tag set, all or nothing. ``tags=None`` leaves tags unchanged."""
    if not isinstance(changes, Mapping):
        raise ValidationFailed("Nothing to update.")
    if not changes and tags is None:
        raise ValidationFailed("Nothing to update.")
    if changes:
        update_case(actor, public_id, changes, expected_version=expected_version)
        expected_version = None  # already checked under the row lock
    if tags is not None:
        set_tags(actor, EntityType.CASE, public_id, tags, expected_version=expected_version)
    return get_case(public_id)


def deletion_log(actor: User, *, limit: int = 50) -> list[CaseDeletionLog]:
    """Admins only: the most recent case deletions (case id, who, when)."""
    require_role(actor, Role.ADMIN)
    limit = max(1, min(int(limit), 500))
    return list(CaseDeletionLog.objects.select_related("deleted_by")[:limit])


# --- reads ---------------------------------------------------------------------------------


def get_case(public_id: str) -> Case:
    case = get_entity(EntityType.CASE, public_id)
    return Case.objects.select_related("project", "assignee", "created_by", "updated_by").get(
        pk=case.pk
    )


def case_detail(public_id: str) -> dict[str, Any]:
    """Everything a case page shows, in one call."""
    from tagging.services import tags_for

    case = get_case(public_id)
    return {
        "case": case,
        "attributes": read_values(EntityType.CASE, case),
        "tags": tags_for(EntityType.CASE, case),
    }


def case_history(public_id: str, *, limit: int = 100):
    return history(EntityType.CASE, public_id, limit=limit)
