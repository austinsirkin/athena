"""Cases: search-as-you-type, dashboard, create, read, update, delete, history."""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response

from cases import queries
from cases import services as case_services
from cases.review import review_status
from cases.workflow import move_case_to_step
from core.entities import EntityType
from core.exceptions import NotFound
from core.ids import is_valid_public_id
from tagging.services import tags_for

from ..permissions import AdminOnly, CreatorOrAbove
from ..presenters import (
    bulk_attributes,
    case_dict,
    case_list,
    deletion_dict,
    event_dict,
    review_dict,
)
from ..serializers import (
    CaseCreateSerializer,
    CaseDetailSerializer,
    CaseListSerializer,
    CaseMoveSerializer,
    CaseUpdateSerializer,
    DeletionListSerializer,
    EventListSerializer,
)
from .base import AthenaView, docs, query_int, query_param, render, results, validated

TAGS = ["cases"]
SEARCH_PARAMS = [
    query_param("q", "Case id, id prefix, or text from the title, description or text fields."),
    query_param("tag", "Tag id; repeat for several (all must match).", many=True),
    query_param("project", "Project id."),
    query_param("assignee", "User id."),
    query_param("created_by", "User id."),
    query_param("limit", "1-100, default 20.", type_=int),
]


def case_response(case, viewer, *, status_code: int = 200) -> Response:
    tags = tags_for(EntityType.CASE, case)
    attributes = bulk_attributes(EntityType.CASE, [case])[case.pk]
    body = case_dict(case, tags=tags, attributes=attributes, viewer=viewer)
    body["review"] = review_dict(review_status(case), viewer)
    return render(CaseDetailSerializer, body, status=status_code)


class CasesView(AthenaView):
    write_permission = CreatorOrAbove

    @docs(
        operation_id="cases_search",
        summary="Search cases (fast enough to call on every keystroke)",
        parameters=SEARCH_PARAMS,
        responses={200: CaseListSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request):
        params = request.query_params
        cases = queries.search_cases(
            params.get("q", ""),
            tags=params.getlist("tag"),
            assignee=params.get("assignee") or None,
            created_by=params.get("created_by") or None,
            project=params.get("project") or None,
            limit=query_int(request, "limit", queries.SEARCH_DEFAULT_LIMIT, low=1, high=100),
        )
        return results(CaseListSerializer, case_list(cases))

    @docs(
        summary="Create a case (Creator or Admin)",
        request=CaseCreateSerializer,
        responses={201: CaseDetailSerializer},
        errors=(400, 401, 403, 404),
        tags=TAGS,
    )
    def post(self, request):
        data = validated(CaseCreateSerializer, request)
        case = case_services.create_case(
            self.actor(),
            title=data["title"],
            description=data.get("description", ""),
            project=data.get("project"),
            assignee=data.get("assignee"),
            attributes=data.get("attributes"),
            tags=data.get("tags", ()),
        )
        case = case_services.get_case(case.public_id)
        return case_response(case, self.actor(), status_code=status.HTTP_201_CREATED)


class RecentCasesView(AthenaView):
    @docs(
        summary="Dashboard: the signed-in user's 10 most recently updated cases",
        responses={200: CaseListSerializer},
        tags=TAGS,
    )
    def get(self, request):
        return results(CaseListSerializer, case_list(queries.recent_cases_for_user(self.actor())))


class LatestCasesView(AthenaView):
    @docs(
        summary="The most recently updated cases of everyone (cases page before a search)",
        parameters=[
            query_param(
                "limit",
                f"1-{queries.SEARCH_MAX_LIMIT}, default {queries.LATEST_DEFAULT_LIMIT}.",
                type_=int,
            )
        ],
        responses={200: CaseListSerializer},
        tags=TAGS,
    )
    def get(self, request):
        limit = query_int(
            request, "limit", queries.LATEST_DEFAULT_LIMIT, low=1, high=queries.SEARCH_MAX_LIMIT
        )
        return results(CaseListSerializer, case_list(queries.latest_cases(limit=limit)))


class CaseStepView(AthenaView):
    permission_classes = [CreatorOrAbove]

    @docs(
        summary="Move a case to a step of its project's review workflow (board drag and drop)",
        request=CaseMoveSerializer,
        responses={200: CaseDetailSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def post(self, request, public_id: str):
        data = validated(CaseMoveSerializer, request)
        move_case_to_step(
            self.actor(), public_id, data["step"], expected_version=data["expected_version"]
        )
        return case_response(case_services.get_case(public_id), self.actor())


class CaseDetailView(AthenaView):
    write_permission = CreatorOrAbove

    @docs(
        summary="One case with tags, custom fields and what the viewer may do",
        responses={200: CaseDetailSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        return case_response(case_services.get_case(public_id), self.actor())

    @docs(
        summary="Update a case (Creator or Admin). expected_version is required.",
        request=CaseUpdateSerializer,
        responses={200: CaseDetailSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def patch(self, request, public_id: str):
        data = validated(CaseUpdateSerializer, request)
        expected_version = data.pop("expected_version")
        tags = data.pop("tags", None)
        case = case_services.edit_case(
            self.actor(), public_id, data, tags=tags, expected_version=expected_version
        )
        return case_response(case, self.actor())

    @docs(
        summary="Delete a case (Admin). Logged in the deletion log; history is kept.",
        parameters=[query_param("expected_version", "Refuse if the case changed.", type_=int)],
        responses={204: None},
        errors=(401, 403, 404, 409),
        tags=TAGS,
    )
    def delete(self, request, public_id: str):
        raw = request.query_params.get("expected_version")
        expected = int(raw) if raw and raw.isdigit() else None
        case_services.delete_case(self.actor(), public_id, expected_version=expected)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def get_permissions(self):
        if self.request.method == "DELETE":
            return [AdminOnly()]
        return super().get_permissions()


class CaseHistoryView(AthenaView):
    @docs(
        summary="A case's change history, newest first (also after deletion)",
        parameters=[query_param("limit", "1-500, default 100.", type_=int)],
        responses={200: EventListSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        if not is_valid_public_id(public_id, "case"):
            raise NotFound("No such case.")
        limit = query_int(request, "limit", 100, low=1, high=500)
        events = case_services.case_history(public_id, limit=limit)
        if not events:
            raise NotFound("No such case.")
        return results(EventListSerializer, [event_dict(e) for e in events])


class DeletedCasesView(AthenaView):
    permission_classes = [AdminOnly]

    @docs(
        summary="Deletion log: which case, who deleted it, when (Admin)",
        parameters=[query_param("limit", "1-500, default 50.", type_=int)],
        responses={200: DeletionListSerializer},
        tags=TAGS,
    )
    def get(self, request):
        limit = query_int(request, "limit", 50, low=1, high=500)
        entries = case_services.deletion_log(self.actor(), limit=limit)
        return results(DeletionListSerializer, [deletion_dict(e) for e in entries])
