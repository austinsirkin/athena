"""Dashboards and search for cases.

``search_cases`` combines any of: free text, tags (all must match), assignee,
creator and project. Free text matches, in order of relevance:
1. an exact case id ("C7K2M9QX4PA"),
2. a case id prefix ("C7K2"),
3. a fragment of the title, description or any text custom field.
Fragments shorter than 3 characters only match title prefixes, because
trigram indexes need 3 characters; this keeps every keystroke fast.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db.models import Case as When_
from django.db.models import Exists, IntegerField, OuterRef, Q, QuerySet, Value, When

from accounts.models import User
from core.entities import EntityType
from core.ids import ALPHABET, PREFIXES, normalize_public_id
from core.registry import get_entity
from core.text import normalize_search_query
from tagging.services import get_tag

from .models import Case, CaseAttributeValue, CaseTag

DASHBOARD_LIMIT = 10
LATEST_DEFAULT_LIMIT = 25
SEARCH_DEFAULT_LIMIT = 20
SEARCH_MAX_LIMIT = 100
MAX_TAG_FILTERS = 10
MIN_FRAGMENT = 3


def recent_cases_for_user(user: User, *, limit: int = DASHBOARD_LIMIT) -> list[Case]:
    """The user's home screen: their most recently updated cases (assigned
    to them or created by them)."""
    limit = max(1, min(int(limit), SEARCH_MAX_LIMIT))
    return list(
        Case.objects.filter(Q(assignee=user) | Q(created_by=user))
        .select_related("project", "assignee")
        .order_by("-updated_at", "-id")[:limit]
    )


def latest_cases(*, limit: object = LATEST_DEFAULT_LIMIT) -> list[Case]:
    """The cases page before anything is searched: the most recently updated
    cases of everyone (every role may read every case)."""
    try:
        limit = int(limit)
    except TypeError, ValueError:
        limit = LATEST_DEFAULT_LIMIT
    limit = max(1, min(limit, SEARCH_MAX_LIMIT))
    return list(
        Case.objects.select_related("project", "assignee").order_by("-updated_at", "-id")[:limit]
    )


def current_cases_for_user(user: User) -> QuerySet[Case]:
    """ "List of their current cases" on a user's profile: assigned to them."""
    return Case.objects.filter(assignee=user).order_by("-updated_at", "-id")


def looks_like_id_prefix(q: str) -> bool:
    upper = q.upper()
    return (
        len(upper) >= 2
        and upper[0] == PREFIXES["case"]
        and all(c in ALPHABET for c in upper[1:])
        and len(upper) <= 11
    )


def text_filter(q: str) -> Q:
    """WHERE clause for free text ``q`` (already normalised, non-empty)."""
    condition = Q(title__istartswith=q)
    if looks_like_id_prefix(q):
        condition |= Q(public_id__startswith=q.upper())
    if len(q) >= MIN_FRAGMENT:
        attr_match = CaseAttributeValue.objects.filter(
            entity=OuterRef("pk"), value_text__icontains=q, definition__is_active=True
        )
        condition |= Q(title__icontains=q) | Q(description__icontains=q) | Exists(attr_match)
    return condition


def relevance(q: str):
    """0 = exact id, 1 = id prefix, 2 = title prefix, 3 = anything else."""
    upper = q.upper()
    return When_(
        When(public_id=upper, then=Value(0)),
        When(public_id__startswith=upper, then=Value(1)),
        When(title__istartswith=q, then=Value(2)),
        default=Value(3),
        output_field=IntegerField(),
    )


def tag_filters(tag_public_ids: Iterable[str]) -> list[Exists]:
    ids = list(dict.fromkeys(tag_public_ids or ()))[:MAX_TAG_FILTERS]
    return [
        Exists(CaseTag.objects.filter(entity=OuterRef("pk"), tag=get_tag(tag_id))) for tag_id in ids
    ]


def search_cases(
    query: object = "",
    *,
    tags: Iterable[str] = (),
    assignee: str | None = None,
    created_by: str | None = None,
    project: str | None = None,
    limit: int = SEARCH_DEFAULT_LIMIT,
) -> list[Case]:
    """Search by any combination of text, tags, people and project.

    Unknown tag/user/project ids raise ``NotFound`` (so the UI can say so);
    an empty search with no filters returns nothing rather than everything.
    """
    limit = max(1, min(int(limit), SEARCH_MAX_LIMIT))
    q = normalize_search_query(query)
    queryset = Case.objects.select_related("project", "assignee")
    filtered = False
    for condition in tag_filters(tags):
        queryset, filtered = queryset.filter(condition), True
    if assignee:
        queryset, filtered = queryset.filter(assignee=get_entity(EntityType.USER, assignee)), True
    if created_by:
        queryset, filtered = (
            queryset.filter(created_by=get_entity(EntityType.USER, created_by)),
            True,
        )
    if project:
        queryset, filtered = queryset.filter(project=get_entity(EntityType.PROJECT, project)), True
    if q:
        exact = normalize_public_id(q)
        if exact and not filtered:
            hit = list(queryset.filter(public_id=exact)[:1])
            if hit:
                return hit
        queryset = queryset.filter(text_filter(q)).annotate(rank=relevance(q))
        return list(queryset.order_by("rank", "-updated_at", "-id")[:limit])
    if not filtered:
        return []
    return list(queryset.order_by("-updated_at", "-id")[:limit])
