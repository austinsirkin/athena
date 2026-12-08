"""Projects: Admins create and edit them and manage membership."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from django.db import IntegrityError, transaction

from accounts.models import Role, User
from accounts.permissions import require_role
from attributes.services import write_values
from audit.diff import diff_fields
from audit.models import Action
from audit.services import record_event
from core.entities import EntityType
from core.exceptions import Conflict, ValidationFailed
from core.ids import normalize_public_id
from core.registry import get_entity
from core.text import clean_text, normalize_search_query

from .models import Project, ProjectMembership
from .workflows import resolve_workflow

NAME_MAX_LENGTH = 120
DESCRIPTION_MAX_LENGTH = 20000
EDITABLE = ("name", "description", "is_archived", "workflow")


def clean_name(raw: object) -> str:
    return clean_text(raw, field="name", max_length=NAME_MAX_LENGTH, required=True)


def clean_description(raw: object) -> str:
    return clean_text(raw, field="description", max_length=DESCRIPTION_MAX_LENGTH, multiline=True)


def snapshot(project: Project) -> dict:
    """Audit-friendly view of the editable fields (public ids, not row ids)."""
    body = {f: getattr(project, f) for f in EDITABLE if f != "workflow"}
    body["workflow"] = project.workflow.public_id if project.workflow_id else None
    return body


def _save(project: Project) -> None:
    try:
        with transaction.atomic():
            project.save()
    except IntegrityError:
        raise Conflict("A project with this name already exists.", code="duplicate") from None


def get_project(public_id: str) -> Project:
    return get_entity(EntityType.PROJECT, public_id)


@transaction.atomic
def create_project(
    actor: User,
    *,
    name: object,
    workflow: object,
    description: object = "",
    attributes: Mapping | None = None,
) -> Project:
    """Every project runs on an existing review workflow (``workflow`` is the
    tag category's public id); its steps become the project board's columns."""
    admin = require_role(actor, Role.ADMIN)
    project = Project(
        name=clean_name(name),
        description=clean_description(description),
        workflow=resolve_workflow(workflow),
        created_by=admin,
        updated_by=admin,
    )
    _save(project)
    attr_changes = write_values(admin, EntityType.PROJECT, project, attributes or {}, creating=True)
    record_event(
        entity_type=EntityType.PROJECT,
        entity_public_id=project.public_id,
        action=Action.CREATED,
        actor=admin,
        entity_version=project.version,
        changes={**diff_fields({}, snapshot(project)), "attributes": attr_changes},
    )
    return project


@transaction.atomic
def update_project(
    actor: User,
    public_id: str,
    changes: Mapping[str, object],
    *,
    expected_version: int | None = None,
) -> Project:
    admin = require_role(actor, Role.ADMIN)
    project = get_entity(EntityType.PROJECT, public_id, for_update=True)
    if expected_version is not None and project.version != expected_version:
        raise Conflict(
            "This project was changed by someone else. Reload and try again.", code="stale_version"
        )
    unknown = set(changes) - set(EDITABLE) - {"attributes"}
    if unknown:
        raise ValidationFailed(
            "Unknown fields.", field_errors={k: ["Cannot be changed."] for k in sorted(unknown)}
        )
    before = snapshot(project)
    if "name" in changes:
        project.name = clean_name(changes["name"])
    if "description" in changes:
        project.description = clean_description(changes["description"])
    if "is_archived" in changes:
        if not isinstance(changes["is_archived"], bool):
            raise ValidationFailed.for_field("is_archived", "Must be true or false.")
        project.is_archived = changes["is_archived"]
    if "workflow" in changes:
        project.workflow = resolve_workflow(changes["workflow"])
    diff = diff_fields(before, snapshot(project))
    attr_changes = write_values(admin, EntityType.PROJECT, project, changes.get("attributes") or {})
    if not diff and not attr_changes:
        return project
    project.version += 1
    project.updated_by = admin
    _save(project)
    if attr_changes:
        diff["attributes"] = attr_changes
    record_event(
        entity_type=EntityType.PROJECT,
        entity_public_id=project.public_id,
        action=Action.UPDATED,
        actor=admin,
        entity_version=project.version,
        changes=diff,
    )
    return project


@transaction.atomic
def edit_project(
    actor: User,
    public_id: str,
    changes: Mapping[str, object],
    *,
    tags: object = None,
    expected_version: int | None = None,
) -> Project:
    """One save of the project edit form: fields, custom fields and the
    complete tag set, all or nothing. ``tags=None`` leaves tags unchanged."""
    from tagging.services import set_tags

    if not isinstance(changes, Mapping) or (not changes and tags is None):
        raise ValidationFailed("Nothing to update.")
    if changes:
        update_project(actor, public_id, changes, expected_version=expected_version)
        expected_version = None  # already checked under the row lock
    if tags is not None:
        set_tags(actor, EntityType.PROJECT, public_id, tags, expected_version=expected_version)
    return get_project(public_id)


@transaction.atomic
def delete_project(actor: User, public_id: str) -> None:
    """Only empty projects can be deleted; archive projects that have cases."""
    admin = require_role(actor, Role.ADMIN)
    project = get_entity(EntityType.PROJECT, public_id, for_update=True)
    if project.cases.exists():
        raise Conflict("This project still has cases; archive it instead.", code="has_cases")
    record_event(
        entity_type=EntityType.PROJECT,
        entity_public_id=project.public_id,
        action=Action.DELETED,
        actor=admin,
        entity_version=project.version,
        changes={"name": project.name},
    )
    project.delete()


def _membership_event(project, action, admin, user) -> None:
    record_event(
        entity_type=EntityType.PROJECT,
        entity_public_id=project.public_id,
        action=action,
        actor=admin,
        entity_version=project.version,
        changes={"user": user.public_id},
    )


@transaction.atomic
def add_member(actor: User, project_public_id: str, user_public_id: str) -> bool:
    admin = require_role(actor, Role.ADMIN)
    project = get_entity(EntityType.PROJECT, project_public_id, for_update=True)
    user = get_entity(EntityType.USER, user_public_id)
    _, created = ProjectMembership.objects.get_or_create(
        project=project, user=user, defaults={"added_by": admin}
    )
    if created:
        _membership_event(project, Action.MEMBER_ADDED, admin, user)
    return created


@transaction.atomic
def remove_member(actor: User, project_public_id: str, user_public_id: str) -> bool:
    admin = require_role(actor, Role.ADMIN)
    project = get_entity(EntityType.PROJECT, project_public_id, for_update=True)
    user = get_entity(EntityType.USER, user_public_id)
    deleted, _ = ProjectMembership.objects.filter(project=project, user=user).delete()
    if deleted:
        _membership_event(project, Action.MEMBER_REMOVED, admin, user)
    return bool(deleted)


def projects_for_user(user: User, *, include_archived: bool = False) -> list[Project]:
    queryset = Project.objects.filter(memberships__user=user)
    if not include_archived:
        queryset = queryset.filter(is_archived=False)
    return list(queryset.order_by("name"))


def search_projects(
    query: object = "", *, include_archived: bool = False, limit: int = 20
) -> list[Project]:
    limit = max(1, min(int(limit), 100))
    q = normalize_search_query(query)
    queryset = (
        Project.objects.all() if include_archived else Project.objects.filter(is_archived=False)
    )
    if not q:
        return list(queryset.order_by("name")[:limit])
    public_id = normalize_public_id(q)
    if public_id:
        exact = list(queryset.filter(public_id=public_id)[:1])
        if exact:
            return exact
    matches = (
        queryset.filter(name__icontains=q) if len(q) >= 3 else queryset.filter(name__istartswith=q)
    )
    return list(matches.order_by("name")[:limit])


def member_public_ids(project: Project) -> Iterable[str]:
    return project.memberships.values_list("user__public_id", flat=True)
