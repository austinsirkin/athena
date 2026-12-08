"""Routes under /api/v1/. Record ids are public ids; the services validate them."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from core import api as meta_api

from .views import attributes, auth, cases, projects, tags, users

urlpatterns = [
    path("meta", meta_api.meta, name="meta"),
    path("schema", SpectacularAPIView.as_view(), name="schema"),
    # auth
    path("auth/csrf", auth.CsrfView.as_view(), name="auth-csrf"),
    path("auth/signup", auth.SignupView.as_view(), name="auth-signup"),
    path("auth/login", auth.LoginView.as_view(), name="auth-login"),
    path("auth/logout", auth.LogoutView.as_view(), name="auth-logout"),
    path("auth/me", auth.MeView.as_view(), name="auth-me"),
    # cases
    path("cases", cases.CasesView.as_view(), name="cases"),
    path("cases/recent", cases.RecentCasesView.as_view(), name="cases-recent"),
    path("cases/latest", cases.LatestCasesView.as_view(), name="cases-latest"),
    path("cases/deleted", cases.DeletedCasesView.as_view(), name="cases-deleted"),
    path("cases/<str:public_id>", cases.CaseDetailView.as_view(), name="case"),
    path("cases/<str:public_id>/step", cases.CaseStepView.as_view(), name="case-step"),
    path("cases/<str:public_id>/history", cases.CaseHistoryView.as_view(), name="case-history"),
    path("cases/<str:public_id>/tags", tags.CaseTagView.as_view(), name="case-tags"),
    path("cases/<str:public_id>/tags/<str:tag_id>", tags.CaseUntagView.as_view(), name="case-tag"),
    # users
    path("users", users.UsersView.as_view(), name="users"),
    path("users/recent", users.RecentUsersView.as_view(), name="users-recent"),
    path("users/<str:public_id>", users.UserDetailView.as_view(), name="user"),
    path("users/<str:public_id>/role", users.UserRoleView.as_view(), name="user-role"),
    path("users/<str:public_id>/avatar", users.UserAvatarView.as_view(), name="user-avatar"),
    path("users/<str:public_id>/cases", users.UserCasesView.as_view(), name="user-cases"),
    path("users/<str:public_id>/history", users.UserHistoryView.as_view(), name="user-history"),
    path("users/<str:public_id>/tags", tags.UserTagView.as_view(), name="user-tags"),
    path("users/<str:public_id>/tags/<str:tag_id>", tags.UserUntagView.as_view(), name="user-tag"),
    # projects
    path("projects", projects.ProjectsView.as_view(), name="projects"),
    path("projects/<str:public_id>", projects.ProjectDetailView.as_view(), name="project"),
    path(
        "projects/<str:public_id>/board", projects.ProjectBoardView.as_view(), name="project-board"
    ),
    path(
        "projects/<str:public_id>/history",
        projects.ProjectHistoryView.as_view(),
        name="project-history",
    ),
    path(
        "projects/<str:public_id>/members/<str:user_id>",
        projects.ProjectMemberView.as_view(),
        name="project-member",
    ),
    path("projects/<str:public_id>/tags", tags.ProjectTagView.as_view(), name="project-tags"),
    path(
        "projects/<str:public_id>/tags/<str:tag_id>",
        tags.ProjectUntagView.as_view(),
        name="project-tag",
    ),
    # tags and review workflows
    path("tags", tags.TagsView.as_view(), name="tags"),
    path("tags/<str:public_id>", tags.TagDetailView.as_view(), name="tag"),
    path("tag-categories", tags.CategoriesView.as_view(), name="tag-categories"),
    path("tag-categories/<str:public_id>", tags.CategoryDetailView.as_view(), name="tag-category"),
    # custom fields
    path("attributes", attributes.AttributesView.as_view(), name="attributes"),
    path("attributes/<str:public_id>", attributes.AttributeDetailView.as_view(), name="attribute"),
    path(
        "attributes/<str:public_id>/usage",
        attributes.AttributeUsageView.as_view(),
        name="attribute-usage",
    ),
]
