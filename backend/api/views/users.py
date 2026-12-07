"""Users: profiles, the Permissions page (recent users, search, roles), icons."""

from __future__ import annotations

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from accounts.models import Role, User, UserAvatar
from accounts.services import avatars, profile, roles
from accounts.services import queries as user_queries
from audit.services import history
from cases import queries as case_queries
from core.entities import EntityType
from core.exceptions import ValidationFailed
from tagging.services import tags_for

from ..permissions import AdminOnly
from ..presenters import bulk_attributes, case_list, event_dict, user_dict, user_list
from ..serializers import (
    AvatarUploadSerializer,
    CaseListSerializer,
    EventListSerializer,
    RoleSerializer,
    UserListSerializer,
    UserSerializer,
    UserUpdateSerializer,
)
from .base import AthenaView, docs, query_int, query_param, render, results, validated

TAGS = ["users"]
FIELD_MAP = {"name": "display_name"}  # API name -> service field


def parse_role_filter(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return Role(raw.strip().lower()).value
    except ValueError:
        raise ValidationFailed.for_field("role", "Choose reader, creator or admin.") from None


def user_response(user: User, viewer: User) -> Response:
    avatar = UserAvatar.objects.filter(user=user).only("user_id", "version").first()
    body = user_dict(
        user,
        viewer=viewer,
        avatar=avatar,
        tags=tags_for(EntityType.USER, user),
        attributes=bulk_attributes(EntityType.USER, [user])[user.pk],
    )
    return render(UserSerializer, body)


class UsersView(AthenaView):
    @docs(
        operation_id="users_search",
        summary="Search users by id, name fragment, or role; email search is Admin-only",
        parameters=[
            query_param("q", "User id, part of a name, or (Admins) an exact email."),
            query_param("role", "reader, creator or admin."),
            query_param("limit", "1-50, default 20.", type_=int),
        ],
        responses={200: UserListSerializer},
        errors=(400, 401, 403),
        tags=TAGS,
    )
    def get(self, request):
        viewer = self.actor()
        q = request.query_params.get("q", "")
        role = parse_role_filter(request.query_params.get("role"))
        limit = query_int(request, "limit", 20, low=1, high=user_queries.SEARCH_MAX_LIMIT)
        if "@" in q and viewer.role != Role.ADMIN:
            found: list[User] = []  # no probing which emails have accounts
        elif q.strip():
            found = user_queries.search_users(q, role=role, limit=limit)
        else:
            found = user_queries.recent_users(limit=limit, role=role)
        return results(UserListSerializer, user_list(found, viewer=viewer))


class RecentUsersView(AthenaView):
    @docs(
        summary="Permissions page: the 20 most recently created users",
        parameters=[query_param("role", "reader, creator or admin.")],
        responses={200: UserListSerializer},
        errors=(400, 401, 403),
        tags=TAGS,
    )
    def get(self, request):
        role = parse_role_filter(request.query_params.get("role"))
        users = user_queries.recent_users(role=role)
        return results(UserListSerializer, user_list(users, viewer=self.actor()))


class UserDetailView(AthenaView):
    @docs(
        summary="A user's profile (email and custom fields only for themself and Admins)",
        responses={200: UserSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        return user_response(user_queries.get_user(public_id), self.actor())

    @docs(
        summary="Edit a user. Anyone may edit their own name and bio; Admins edit every "
        "field except the id, plus custom fields and tags.",
        request=UserUpdateSerializer,
        responses={200: UserSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def patch(self, request, public_id: str):
        data = validated(UserUpdateSerializer, request)
        attributes = data.pop("attributes", None)
        tags = data.pop("tags", None)
        changes = {FIELD_MAP.get(k, k): v for k, v in data.items()}
        user = profile.edit_user(self.actor(), public_id, changes, attributes=attributes, tags=tags)
        return user_response(user, self.actor())


class UserRoleView(AthenaView):
    permission_classes = [AdminOnly]

    @docs(
        summary="Set a user's role (Admin; re-checked on every request). "
        "The last Admin cannot be demoted.",
        request=RoleSerializer,
        responses={200: UserSerializer},
        errors=(400, 401, 403, 404, 409),
        tags=TAGS,
    )
    def put(self, request, public_id: str):
        data = validated(RoleSerializer, request)
        user = roles.change_role(self.actor(), public_id, data["role"])
        return user_response(user, self.actor())


class UserCasesView(AthenaView):
    @docs(
        summary="A user's current cases (assigned to them), most recently updated first",
        parameters=[query_param("limit", "1-100, default 50.", type_=int)],
        responses={200: CaseListSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        user = user_queries.get_user(public_id)
        limit = query_int(request, "limit", 50, low=1, high=100)
        cases = case_queries.current_cases_for_user(user).select_related("project", "assignee")
        return results(CaseListSerializer, case_list(cases[:limit]))


class UserHistoryView(AthenaView):
    permission_classes = [AdminOnly]

    @docs(
        summary="A user's change history (Admin)",
        parameters=[query_param("limit", "1-500, default 100.", type_=int)],
        responses={200: EventListSerializer},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        user = user_queries.get_user(public_id)
        limit = query_int(request, "limit", 100, low=1, high=500)
        events = history(EntityType.USER, user.public_id, limit=limit)
        return results(EventListSerializer, [event_dict(e) for e in events])


def read_upload(request) -> bytes:
    upload = request.FILES.get("image")
    if upload is None:
        raise ValidationFailed.for_field("avatar", "Upload an image file.")
    if upload.size is not None and upload.size > avatars.MAX_UPLOAD_BYTES:
        raise ValidationFailed.for_field("avatar", "Image must be 5 MB or smaller.")
    return upload.read(avatars.MAX_UPLOAD_BYTES + 1)


def png_response(avatar: UserAvatar) -> HttpResponse:
    response = HttpResponse(bytes(avatar.image), content_type="image/png")
    response["ETag"] = f'"{avatar.version}"'
    response["Cache-Control"] = "private, no-cache"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Content-Disposition"] = 'inline; filename="avatar.png"'
    return response


class UserAvatarView(AthenaView):
    parser_classes = [MultiPartParser]

    @extend_schema(
        summary="The user's 256x256 PNG icon (ETag = version)",
        responses={
            (200, "image/png"): OpenApiResponse(OpenApiTypes.BINARY),
            304: OpenApiResponse(description="Not modified"),
            404: OpenApiResponse(description="No icon set"),
        },
        tags=TAGS,
    )
    def get(self, request, public_id: str):
        avatar = avatars.get_avatar(public_id)
        if avatar is None:
            return Response(
                {"code": "not_found", "message": "This user has no icon."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if request.headers.get("If-None-Match") == f'"{avatar.version}"':
            response = HttpResponse(status=status.HTTP_304_NOT_MODIFIED)
            response["ETag"] = f'"{avatar.version}"'
            return response
        return png_response(avatar)

    @docs(
        summary="Upload an icon (multipart field 'image'); yourself, or anyone as Admin",
        request={"multipart/form-data": AvatarUploadSerializer},
        responses={200: UserSerializer},
        errors=(400, 401, 403, 404),
        tags=TAGS,
    )
    def put(self, request, public_id: str):
        avatars.set_avatar(self.actor(), public_id, read_upload(request))
        return user_response(user_queries.get_user(public_id), self.actor())

    @docs(
        summary="Remove the icon",
        responses={204: None},
        errors=(401, 403, 404),
        tags=TAGS,
    )
    def delete(self, request, public_id: str):
        avatars.remove_avatar(self.actor(), public_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
