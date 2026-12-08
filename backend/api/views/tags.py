"""Tags, tag categories (exclusive categories are Admin-named review steps),
and applying or removing one tag on a case, user or project."""

from __future__ import annotations

from collections import defaultdict

from rest_framework import status

from core.entities import EntityType
from tagging import services as tag_services
from tagging.models import Tag

from ..permissions import AdminOnly, CreatorOrAbove
from ..presenters import category_dict, tag_dict
from ..serializers import (
    CategoryListSerializer,
    CategorySerializer,
    CategoryWriteSerializer,
    ChangedSerializer,
    TagCreateSerializer,
    TagListSerializer,
    TagRefSerializer,
    TagSerializer,
    TagUpdateSerializer,
)
from .base import AthenaView, docs, query_bool, query_int, query_param, render, results, validated

TAGS = ["tags"]
# API names -> service field names for categories.
CATEGORY_FIELDS = {"exclusive": "is_exclusive", "restricted": "is_restricted"}


def category_changes(data: dict) -> dict:
    return {CATEGORY_FIELDS.get(k, k): v for k, v in data.items()}


def tags_by_category(include_inactive: bool) -> dict[int, list[Tag]]:
    queryset = Tag.objects.filter(category__isnull=False).select_related("category")
    if not include_inactive:
        queryset = queryset.filter(is_active=True)
    grouped: dict[int, list[Tag]] = defaultdict(list)
    for tag in queryset.order_by("position", "name"):
        grouped[tag.category_id].append(tag)
    return grouped


def category_response(category, *, status_code: int = 200):
    tags = tags_by_category(include_inactive=True).get(category.pk, [])
    return render(CategorySerializer, category_dict(category, tags), status=status_code)


class TagsView(AthenaView):
    write_permission = CreatorOrAbove

    @docs(
        operation_id="tags_search",
        summary="Search active tags (prefix matches first)",
        parameters=[
            query_param("q", "Part of the tag name."),
            query_param("applies_to", "case, user or project: only tags usable there."),
            query_param("limit", "1-100, default 20.", type_=int),
        ],
        responses={200: TagListSerializer},
        errors=(400, 401, 403),
        tags=TAGS,
    )
    def get(self, request):
        found = tag_services.search_tags(
            request.query_params.get("q", ""),
            entity_type=request.query_params.get("applies_to") or None,
            limit=query_int(request, "limit", 20, low=1, high=100),
        )
        return results(TagListSerializer, [tag_dict(t) for t in found])

    @docs(
        summary="Create a tag (Creator: plain labels; Admin: any category)",
        request=TagCreateSerializer,
        responses={201: TagSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def post(self, request):
        data = validated(TagCreateSerializer, request)
        tag = tag_services.create_tag(
            self.actor(),
            name=data["name"],
            category_public_id=data.get("category") or None,
            color=data.get("color"),
            description=data.get("description", ""),
            position=data.get("position"),
            requires_admin=data.get("requires_admin", False),
        )
        return render(TagSerializer, tag_dict(tag), status=status.HTTP_201_CREATED)


class TagDetailView(AthenaView):
    write_permission = AdminOnly

    @docs(summary="One tag", responses={200: TagSerializer}, errors=(401, 403, 404), tags=TAGS)
    def get(self, request, public_id: str):
        return render(TagSerializer, tag_dict(tag_services.get_tag(public_id)))

    @docs(
        summary="Rename, recolour, reorder or retire a tag (Admin)",
        request=TagUpdateSerializer,
        responses={200: TagSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def patch(self, request, public_id: str):
        data = validated(TagUpdateSerializer, request)
        tag = tag_services.update_tag(self.actor(), public_id, data)
        return render(TagSerializer, tag_dict(tag_services.get_tag(tag.public_id)))


class CategoriesView(AthenaView):
    write_permission = AdminOnly

    @docs(
        operation_id="tag_categories_list",
        summary="Tag categories with their tags; exclusive ones are review workflows",
        parameters=[query_param("include_inactive", "true to include retired tags.")],
        responses={200: CategoryListSerializer},
        tags=TAGS,
    )
    def get(self, request):
        grouped = tags_by_category(query_bool(request, "include_inactive"))
        body = [category_dict(c, grouped.get(c.pk, [])) for c in tag_services.list_categories()]
        return results(CategoryListSerializer, body)

    @docs(
        summary="Create a tag category or review workflow (Admin)",
        request=CategoryWriteSerializer,
        responses={201: CategorySerializer},
        errors=(400, 401, 403, 409),
        tags=TAGS,
    )
    def post(self, request):
        data = category_changes(validated(CategoryWriteSerializer, request))
        name = data.pop("name", None)
        description = data.pop("description", "")
        category = tag_services.create_category(
            self.actor(), name=name, description=description, **data
        )
        return category_response(category, status_code=status.HTTP_201_CREATED)


class CategoryDetailView(AthenaView):
    write_permission = AdminOnly

    @docs(
        summary="One category with all its tags",
        responses={200: CategorySerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        return category_response(tag_services.get_category(public_id))

    @docs(
        summary="Rename or reconfigure a category (Admin)",
        request=CategoryWriteSerializer,
        responses={200: CategorySerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def patch(self, request, public_id: str):
        data = category_changes(validated(CategoryWriteSerializer, request))
        category = tag_services.update_category(self.actor(), public_id, data)
        return category_response(category)


def entity_tagging_view(entity_type: EntityType):
    """Build the apply/remove view for one record type."""
    label = entity_type.label.lower()

    class EntityTagView(AthenaView):
        @docs(
            summary=f"Apply a tag to a {label}; a review step replaces the current step",
            request=TagRefSerializer,
            responses={200: ChangedSerializer},
            errors=(400, 401, 403, 404),
            tags=TAGS,
        )
        def post(self, request, public_id: str):
            data = validated(TagRefSerializer, request)
            changed = tag_services.apply_tag(self.actor(), entity_type, public_id, data["tag"])
            return render(ChangedSerializer, {"changed": changed})

    class EntityUntagView(AthenaView):
        @docs(
            summary=f"Remove a tag from a {label}",
            responses={200: ChangedSerializer},
            errors=(401, 403, 404),
            tags=TAGS,
        )
        def delete(self, request, public_id: str, tag_id: str):
            changed = tag_services.remove_tag(self.actor(), entity_type, public_id, tag_id)
            return render(ChangedSerializer, {"changed": changed})

    name = entity_type.label
    EntityTagView.__name__ = EntityTagView.__qualname__ = f"{name}TagView"
    EntityUntagView.__name__ = EntityUntagView.__qualname__ = f"{name}UntagView"
    return EntityTagView, EntityUntagView


CaseTagView, CaseUntagView = entity_tagging_view(EntityType.CASE)
UserTagView, UserUntagView = entity_tagging_view(EntityType.USER)
ProjectTagView, ProjectUntagView = entity_tagging_view(EntityType.PROJECT)
