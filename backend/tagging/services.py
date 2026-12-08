"""Tag categories, tags, and applying tags to cases, users and projects.

Who may do what:
* Admins create and edit categories, edit or retire any tag, and may tag
  anything.
* Creators may create plain labels (no category, or an unrestricted
  category) and apply unrestricted tags to cases.
* Readers can only read tags.

Applying a tag from an exclusive category replaces the entity's current tag
in that category (a workflow step change); both halves are audited.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.db import IntegrityError, transaction
from django.db.models import Count, Max

from accounts.models import Role, User
from accounts.permissions import require_role
from audit.models import Action
from audit.services import record_event
from core.entities import EntityType
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from core.ids import is_valid_public_id
from core.registry import get_entity, parse_entity_type, tagging_model, touch
from core.text import clean_text, normalize_search_query

from . import rules
from .models import COLOR_VALIDATOR, DEFAULT_COLOR, Tag, TagCategory
from .rules import StepChange, StepOrderChange

NAME_MAX_LENGTH = 60
DESCRIPTION_MAX_LENGTH = 2000
# Minimum role needed to apply/remove tags on each kind of record.
TAGGING_ROLE = {
    EntityType.CASE: Role.CREATOR,
    EntityType.USER: Role.ADMIN,
    EntityType.PROJECT: Role.ADMIN,
}
CATEGORY_FLAGS = (
    "is_exclusive",
    "is_restricted",
    "applies_to_cases",
    "applies_to_users",
    "applies_to_projects",
)
MAX_TAGS_PER_RECORD = 50


# --- validation helpers -------------------------------------------------------


ADMIN_GATE_DENIED = "Only Admins can decide which steps need an Admin."


def clean_name(raw: object) -> str:
    return clean_text(raw, field="name", max_length=NAME_MAX_LENGTH, required=True)


def clean_description(raw: object) -> str:
    return clean_text(raw, field="description", max_length=DESCRIPTION_MAX_LENGTH, multiline=True)


def clean_color(raw: object) -> str:
    if raw is None:
        return DEFAULT_COLOR
    if not isinstance(raw, str) or not COLOR_VALIDATOR.regex.fullmatch(raw):
        raise ValidationFailed.for_field("color", "Use a hex colour like #0B7A75.")
    return raw.upper()


def clean_position(raw: object) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 1_000_000:
        raise ValidationFailed.for_field("position", "Must be a whole number from 0.")
    return raw


def clean_flag(name: str, raw: object) -> bool:
    if not isinstance(raw, bool):
        raise ValidationFailed.for_field(name, "Must be true or false.")
    return raw


def get_category(public_id: object, *, for_update: bool = False) -> TagCategory:
    if not is_valid_public_id(public_id, "tag_category"):
        raise NotFound("No such tag category.")
    queryset = TagCategory.objects.select_for_update() if for_update else TagCategory.objects
    try:
        return queryset.get(public_id=public_id)
    except TagCategory.DoesNotExist:
        raise NotFound("No such tag category.") from None


def get_tag(public_id: object, *, for_update: bool = False) -> Tag:
    if not is_valid_public_id(public_id, "tag"):
        raise NotFound("No such tag.")
    queryset = Tag.objects.select_for_update(of=("self",)) if for_update else Tag.objects
    try:
        return queryset.select_related("category").get(public_id=public_id)
    except Tag.DoesNotExist:
        raise NotFound("No such tag.") from None


def _save_unique(obj, message: str) -> None:
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        raise Conflict(message, code="duplicate") from None


# --- categories ----------------------------------------------------------------


@transaction.atomic
def create_category(
    actor: User, *, name: object, description: object = "", **options
) -> TagCategory:
    admin = require_role(actor, Role.ADMIN)
    category = TagCategory(
        name=clean_name(name), description=clean_description(description), created_by=admin
    )
    for key, raw in options.items():
        if key == "position":
            category.position = clean_position(raw)
        elif key in CATEGORY_FLAGS:
            setattr(category, key, clean_flag(key, raw))
        else:
            raise ValidationFailed.for_field(key, "Unknown field.")
    _save_unique(category, "A tag category with this name already exists.")
    return category


def exclusive_violations(category: TagCategory) -> bool:
    """True if any record holds two or more tags of ``category``."""
    for entity_type in EntityType:
        model = tagging_model(entity_type)
        crowded = (
            model.objects.filter(tag__category=category)
            .values("entity")
            .annotate(n=Count("id"))
            .filter(n__gt=1)
        )
        if crowded.exists():
            return True
    return False


def sync_exclusive_column(category: TagCategory) -> None:
    value = category.pk if category.is_exclusive else None
    for entity_type in EntityType:
        tagging_model(entity_type).objects.filter(tag__category=category).update(
            exclusive_category=value
        )


def workflow_still_valid(category: TagCategory) -> bool:
    """False if projects use ``category`` as their workflow and it would no
    longer qualify as one (exclusive and applying to cases)."""
    if category.is_exclusive and category.applies_to_cases:
        return True
    return not category.projects.exists()


@transaction.atomic
def update_category(actor: User, public_id: str, changes: Mapping[str, object]) -> TagCategory:
    require_role(actor, Role.ADMIN)
    category = get_category(public_id, for_update=True)
    was_exclusive = category.is_exclusive
    for key, raw in changes.items():
        if key == "name":
            category.name = clean_name(raw)
        elif key == "description":
            category.description = clean_description(raw)
        elif key == "position":
            category.position = clean_position(raw)
        elif key in CATEGORY_FLAGS:
            setattr(category, key, clean_flag(key, raw))
        else:
            raise ValidationFailed.for_field(key, "Unknown or read-only field.")
    if not workflow_still_valid(category):
        raise Conflict(
            "Projects use this category as their review workflow, so it must stay "
            "exclusive and used on cases. Move those projects to another workflow first.",
            code="workflow_in_use",
        )
    if category.is_exclusive and not was_exclusive and exclusive_violations(category):
        raise Conflict(
            "Some records carry more than one tag from this category; "
            "remove the extras before making it exclusive.",
            code="exclusive_violation",
        )
    _save_unique(category, "A tag category with this name already exists.")
    if category.is_exclusive != was_exclusive:
        sync_exclusive_column(category)
    return category


def list_categories() -> list[TagCategory]:
    return list(TagCategory.objects.all())


# --- tags ----------------------------------------------------------------------------


@transaction.atomic
def create_tag(
    actor: User,
    *,
    name: object,
    category_public_id: str | None = None,
    color: object = None,
    description: object = "",
    position: object = None,
    requires_admin: object = False,
) -> Tag:
    """Without a ``position`` the tag goes after its category's last tag, so
    steps added one by one keep the order they were added in."""
    fresh = require_role(actor, Role.CREATOR)
    category = get_category(category_public_id, for_update=True) if category_public_id else None
    if category is not None and fresh.role != Role.ADMIN:
        # Category tags are review steps or curated lists; Creators add free tags.
        raise PermissionDenied("Only Admins can add tags to a category.")
    gated = clean_flag("requires_admin", requires_admin)
    if gated and fresh.role != Role.ADMIN:
        raise PermissionDenied(ADMIN_GATE_DENIED)
    tag = Tag(
        name=clean_name(name),
        category=category,
        color=clean_color(color),
        description=clean_description(description),
        position=next_position(category) if position is None else clean_position(position),
        requires_admin=gated,
        created_by=fresh,
    )
    before = active_steps_of(category)
    _save_unique(tag, "A tag with this name already exists here.")
    report_order_change(fresh, category, before)
    return tag


def next_position(category: TagCategory | None) -> int:
    """One past the highest position among ``category``'s tags (0 for free tags)."""
    if category is None:
        return 0
    highest = Tag.objects.filter(category=category).aggregate(top=Max("position"))["top"]
    return 0 if highest is None else highest + 1


@transaction.atomic
def update_tag(actor: User, public_id: str, changes: Mapping[str, object]) -> Tag:
    """Admins rename, recolour, reorder, retire (``is_active``) a tag, or
    set whether moving a case into it needs an Admin (``requires_admin``).
    Moving a tag between categories is not allowed: create a new tag."""
    admin = require_role(actor, Role.ADMIN)
    tag = get_tag(public_id, for_update=True)
    before = active_steps_of(lock_category(tag.category))
    for key, raw in changes.items():
        if key == "name":
            tag.name = clean_name(raw)
        elif key == "description":
            tag.description = clean_description(raw)
        elif key == "color":
            tag.color = clean_color(raw)
        elif key == "position":
            tag.position = clean_position(raw)
        elif key == "is_active":
            tag.is_active = clean_flag(key, raw)
        elif key == "requires_admin":
            tag.requires_admin = clean_flag(key, raw)
        else:
            raise ValidationFailed.for_field(key, "Unknown or read-only field.")
    if not tag.is_active and is_last_step_of_used_workflow(tag):
        raise Conflict(
            "This is the last active step of a review workflow that projects use; "
            "add another step before retiring it.",
            code="last_step",
        )
    _save_unique(tag, "A tag with this name already exists here.")
    report_order_change(admin, tag.category, before)
    return tag


def lock_category(category: TagCategory | None) -> TagCategory | None:
    """Lock the category row so two step edits of one workflow run one at a time."""
    if category is None:
        return None
    return TagCategory.objects.select_for_update().get(pk=category.pk)


def active_steps_of(category: TagCategory | None) -> tuple[Tag, ...]:
    """The category's active tags in step order (empty for no category)."""
    if category is None:
        return ()
    return tuple(
        Tag.objects.filter(category=category, is_active=True).order_by("position", "name", "pk")
    )


def report_order_change(actor: User, category: TagCategory | None, before: tuple) -> None:
    """Tell the step order rules what an edit did to the category's steps.
    Runs after the write, inside the caller's transaction, so a rule that
    raises undoes the edit."""
    if category is None:
        return
    rules.check_order(StepOrderChange(actor, category, before, active_steps_of(category)))


def is_last_step_of_used_workflow(tag: Tag) -> bool:
    category = tag.category
    if category is None or not category.projects.exists():
        return False
    return not category.tags.filter(is_active=True).exclude(pk=tag.pk).exists()


def search_tags(
    query: object = "", *, entity_type: str | None = None, limit: int = 20
) -> list[Tag]:
    """Active tags whose name contains ``query`` (prefix matches first)."""
    limit = max(1, min(int(limit), 100))
    q = normalize_search_query(query, max_length=60)
    queryset = Tag.objects.filter(is_active=True).select_related("category")
    if entity_type is not None:
        field = f"applies_to_{parse_entity_type(entity_type).value}s"
        queryset = queryset.filter(category__isnull=True) | queryset.filter(
            **{f"category__{field}": True}
        )
    if q:
        queryset = queryset.filter(name__icontains=q)
    tags = list(queryset[:200])
    tags.sort(key=lambda t: (not t.name.lower().startswith(q.lower()), t.name.lower()))
    return tags[:limit]


# --- applying tags ---------------------------------------------------------------------


def check_can_apply(actor: User, entity_type: EntityType, tag: Tag) -> User:
    fresh = require_role(actor, TAGGING_ROLE[entity_type])
    if not tag.is_active:
        raise ValidationFailed.for_field("tag", "This tag has been retired.")
    category = tag.category
    if category is not None:
        if not category.applies_to(entity_type):
            raise ValidationFailed.for_field("tag", f"This tag cannot be used on a {entity_type}.")
        if category.is_restricted and fresh.role != Role.ADMIN:
            raise PermissionDenied("Only Admins can apply tags from this category.")
    return fresh


def _audit_tag(entity_type, entity, action, actor, tag) -> None:
    record_event(
        entity_type=entity_type,
        entity_public_id=entity.public_id,
        action=action,
        actor=actor,
        entity_version=getattr(entity, "version", None),
        changes={"tag": tag.public_id, "name": tag.name},
    )


def exclusive_category(tag: Tag) -> TagCategory | None:
    return tag.category if tag.category_id and tag.category.is_exclusive else None


def check_step_change(actor, entity_type, entity, category, old, new, field="tags") -> None:
    rules.check(StepChange(actor, entity_type, entity, category, old, new, field))


def attach_tag(
    actor: User, entity_type: EntityType, entity, tag: Tag, *, field: str = "tags"
) -> bool:
    """Apply ``tag`` to a locked ``entity`` (no touch/permission checks).
    Replaces the record's other tag of the same exclusive category, after the
    step rules allow it. Returns False if it was already applied."""
    model = tagging_model(entity_type)
    if model.objects.filter(entity=entity, tag=tag).exists():
        return False
    exclusive = exclusive_category(tag)
    if exclusive is not None:
        olds = list(
            model.objects.filter(entity=entity, exclusive_category=exclusive).select_related("tag")
        )
        previous = olds[0].tag if olds else None
        check_step_change(actor, entity_type, entity, exclusive, previous, tag, field)
        for old in olds:
            old.delete()
            _audit_tag(entity_type, entity, Action.UNTAGGED, actor, old.tag)
    model.objects.create(entity=entity, tag=tag, exclusive_category=exclusive, tagged_by=actor)
    _audit_tag(entity_type, entity, Action.TAGGED, actor, tag)
    return True


@transaction.atomic
def apply_tag(actor: User, entity_type: object, entity_public_id: str, tag_public_id: str) -> bool:
    kind = parse_entity_type(entity_type)
    tag = get_tag(tag_public_id)
    fresh = check_can_apply(actor, kind, tag)
    entity = get_entity(kind, entity_public_id, for_update=True)
    if tagging_model(kind).objects.filter(entity=entity, tag=tag).exists():
        return False
    touch(entity, fresh)  # bump first so audit rows carry the new version
    return attach_tag(fresh, kind, entity, tag)


def check_can_remove(actor: User, tag: Tag) -> None:
    if tag.category_id and tag.category.is_restricted and actor.role != Role.ADMIN:
        raise PermissionDenied("Only Admins can remove tags from this category.")


@transaction.atomic
def remove_tag(actor: User, entity_type: object, entity_public_id: str, tag_public_id: str) -> bool:
    kind = parse_entity_type(entity_type)
    tag = get_tag(tag_public_id)
    fresh = require_role(actor, TAGGING_ROLE[kind])
    check_can_remove(fresh, tag)
    entity = get_entity(kind, entity_public_id, for_update=True)
    rows = tagging_model(kind).objects.filter(entity=entity, tag=tag)
    exclusive = exclusive_category(tag)
    if exclusive is not None and rows.exists():
        check_step_change(fresh, kind, entity, exclusive, tag, None)
    deleted, _ = rows.delete()
    if deleted:
        touch(entity, fresh)
        _audit_tag(kind, entity, Action.UNTAGGED, fresh, tag)
    return bool(deleted)


def clean_tag_ids(raw: object) -> list[str]:
    """A list of tag public ids, de-duplicated in order. Raises ``ValidationFailed``."""
    if not isinstance(raw, list | tuple) or not all(isinstance(t, str) for t in raw):
        raise ValidationFailed.for_field("tags", "Must be a list of tag ids.")
    ids = list(dict.fromkeys(raw))
    if len(ids) > MAX_TAGS_PER_RECORD:
        raise ValidationFailed.for_field("tags", f"At most {MAX_TAGS_PER_RECORD} tags.")
    return ids


def check_one_per_exclusive_category(tags: list[Tag]) -> None:
    """Refuse a tag set holding two steps of the same exclusive category."""
    seen: set[int] = set()
    for tag in tags:
        if tag.category_id and tag.category.is_exclusive:
            if tag.category_id in seen:
                raise ValidationFailed.for_field(
                    "tags", f'Choose only one tag from "{tag.category.name}".'
                )
            seen.add(tag.category_id)


def check_version(entity, expected_version: int | None) -> None:
    if expected_version is not None and getattr(entity, "version", None) != expected_version:
        raise Conflict(
            "This record was changed by someone else. Reload and try again.",
            code="stale_version",
        )


@transaction.atomic
def set_tags(
    actor: User,
    entity_type: object,
    entity_public_id: str,
    tag_public_ids: object,
    *,
    expected_version: int | None = None,
) -> bool:
    """Make the record's tags exactly ``tag_public_ids`` (the edit form's tag
    picker). Every addition and removal is permission-checked before anything
    changes, the version is bumped once, and each change is audited.
    Returns True if anything changed."""
    kind = parse_entity_type(entity_type)
    fresh = require_role(actor, TAGGING_ROLE[kind])
    wanted = [get_tag(t) for t in clean_tag_ids(tag_public_ids)]
    check_one_per_exclusive_category(wanted)
    entity = get_entity(kind, entity_public_id, for_update=True)
    check_version(entity, expected_version)
    model = tagging_model(kind)
    current = {
        row.tag.public_id: row.tag
        for row in model.objects.filter(entity=entity).select_related("tag__category")
    }
    wanted_ids = {t.public_id for t in wanted}
    to_add = [t for t in wanted if t.public_id not in current]
    to_remove = [t for pid, t in current.items() if pid not in wanted_ids]
    for tag in to_add:
        check_can_apply(fresh, kind, tag)
    for tag in to_remove:
        check_can_remove(fresh, tag)
    if not to_add and not to_remove:
        return False
    touch(entity, fresh)
    replaced = {t.category_id for t in to_add if exclusive_category(t) is not None}
    for tag in to_remove:
        if tag.category_id in replaced:
            continue  # attach_tag swaps it, so the rules see one step change
        exclusive = exclusive_category(tag)
        if exclusive is not None:
            check_step_change(fresh, kind, entity, exclusive, tag, None)
        model.objects.filter(entity=entity, tag=tag).delete()
        _audit_tag(kind, entity, Action.UNTAGGED, fresh, tag)
    for tag in to_add:
        attach_tag(fresh, kind, entity, tag)
    return True


def tags_for(entity_type: object, entity) -> list[Tag]:
    model = tagging_model(parse_entity_type(entity_type))
    return [
        row.tag
        for row in model.objects.filter(entity=entity)
        .select_related("tag__category")
        .order_by("tag__category__position", "tag__position", "tag__name")
    ]
