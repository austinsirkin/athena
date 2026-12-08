"""Projects: top-nav list, detail, Admin create/edit/delete, membership."""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response

from accounts.models import User
from audit.services import history
from core.entities import EntityType
from projects import services as project_services
from projects.board import COLUMN_DEFAULT_LIMIT, COLUMN_MAX_LIMIT, project_board
from tagging.services import tags_for

from ..permissions import AdminOnly
from ..presenters import board_dict, bulk_attributes, event_dict, project_dict, project_list
from ..serializers import (
    BoardSerializer,
    ChangedSerializer,
    EventListSerializer,
    ProjectCreateSerializer,
    ProjectListSerializer,
    ProjectSerializer,
    ProjectUpdateSerializer,
)
from .base import AthenaView, docs, query_bool, query_int, query_param, render, results, validated

TAGS = ["projects"]


def project_response(project, *, status_code: int = 200) -> Response:
    members = list(User.objects.filter(project_memberships__project=project).order_by("pk"))
    body = project_dict(
        project,
        tags=tags_for(EntityType.PROJECT, project),
        attributes=bulk_attributes(EntityType.PROJECT, [project])[project.pk],
        members=members,
    )
    return render(ProjectSerializer, body, status=status_code)


class ProjectsView(AthenaView):
    write_permission = AdminOnly

    @docs(
        operation_id="projects_list",
        summary="List or search projects (top nav)",
        parameters=[
            query_param("q", "Project id or part of the name."),
            query_param("mine", "true: only projects the signed-in user belongs to."),
            query_param("include_archived", "true to include archived projects."),
            query_param("limit", "1-100, default 50.", type_=int),
        ],
        responses={200: ProjectListSerializer},
        tags=TAGS,
    )
    def get(self, request):
        include_archived = query_bool(request, "include_archived")
        if query_bool(request, "mine"):
            found = project_services.projects_for_user(
                self.actor(), include_archived=include_archived
            )
        else:
            found = project_services.search_projects(
                request.query_params.get("q", ""),
                include_archived=include_archived,
                limit=query_int(request, "limit", 50, low=1, high=100),
            )
        return results(ProjectListSerializer, project_list(found))

    @docs(
        summary="Create a project (Admin)",
        request=ProjectCreateSerializer,
        responses={201: ProjectSerializer},
        errors=(400, 401, 403, 409),
        tags=TAGS,
    )
    def post(self, request):
        data = validated(ProjectCreateSerializer, request)
        project = project_services.create_project(
            self.actor(),
            name=data["name"],
            workflow=data["workflow"],
            description=data.get("description", ""),
            attributes=data.get("attributes"),
        )
        return project_response(project, status_code=status.HTTP_201_CREATED)


class ProjectDetailView(AthenaView):
    write_permission = AdminOnly

    @docs(
        summary="One project with members, tags and custom fields",
        responses={200: ProjectSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        return project_response(project_services.get_project(public_id))

    @docs(
        summary="Edit a project (Admin); every field except the id",
        request=ProjectUpdateSerializer,
        responses={200: ProjectSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def patch(self, request, public_id: str):
        data = validated(ProjectUpdateSerializer, request)
        expected_version = data.pop("expected_version", None)
        tags = data.pop("tags", None)
        project = project_services.edit_project(
            self.actor(), public_id, data, tags=tags, expected_version=expected_version
        )
        return project_response(project)

    @docs(
        summary="Delete an empty project (Admin); archive projects that have cases",
        responses={204: None},
        errors=(401, 403, 404, 409),
        tags=TAGS,
    )
    def delete(self, request, public_id: str):
        project_services.delete_project(self.actor(), public_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProjectMemberView(AthenaView):
    permission_classes = [AdminOnly]

    @docs(
        summary="Add a user to a project (Admin)",
        request=None,
        responses={200: ChangedSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def post(self, request, public_id: str, user_id: str):
        changed = project_services.add_member(self.actor(), public_id, user_id)
        return render(ChangedSerializer, {"changed": changed})

    @docs(
        summary="Remove a user from a project (Admin)",
        responses={200: ChangedSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def delete(self, request, public_id: str, user_id: str):
        changed = project_services.remove_member(self.actor(), public_id, user_id)
        return render(ChangedSerializer, {"changed": changed})


class ProjectHistoryView(AthenaView):
    @docs(
        summary="A project's change history, newest first",
        parameters=[query_param("limit", "1-500, default 100.", type_=int)],
        responses={200: EventListSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        project = project_services.get_project(public_id)
        limit = query_int(request, "limit", 100, low=1, high=500)
        events = history(EntityType.PROJECT, project.public_id, limit=limit)
        return results(EventListSerializer, [event_dict(e) for e in events])


class ProjectBoardView(AthenaView):
    @docs(
        summary="The project's cases in one column per review step (swim lanes)",
        parameters=[
            query_param(
                "per_column",
                f"Cases per column, 1-{COLUMN_MAX_LIMIT}, default {COLUMN_DEFAULT_LIMIT}.",
                type_=int,
            )
        ],
        responses={200: BoardSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        project = project_services.get_project(public_id)
        per_column = query_int(
            request, "per_column", COLUMN_DEFAULT_LIMIT, low=1, high=COLUMN_MAX_LIMIT
        )
        return render(BoardSerializer, board_dict(project_board(project, per_column=per_column)))
