"""Every route, every role: nothing is reachable without the right access."""

from __future__ import annotations

import pytest

from api.urls import urlpatterns
from cases.services import create_case
from projects.services import create_project
from tagging.services import create_category, create_tag
from tagging.testing import review_workflow_id

from .conftest import API, client_for

pytestmark = pytest.mark.django_db
PUBLIC = {"meta", "schema", "auth-csrf", "auth-signup", "auth-login", "auth-logout"}


@pytest.fixture
def ids(admin, creator, reader):
    project = create_project(admin, workflow=review_workflow_id(admin), name="P")
    category = create_category(admin, name="G")
    return {
        "case": create_case(creator, title="C").public_id,
        "user": reader.public_id,
        "project": project.public_id,
        "tag": create_tag(admin, name="T", category_public_id=category.public_id).public_id,
        "category": category.public_id,
    }


def concrete_path(pattern, ids) -> str:
    route = str(pattern.pattern)
    prefix = route.split("/")[0]
    kind = {
        "cases": "case",
        "users": "user",
        "projects": "project",
        "tags": "tag",
        "tag-categories": "category",
        "attributes": "case",
    }.get(prefix)
    route = route.replace("<str:public_id>", ids.get(kind, "XAAAAAAAAAA"))
    route = route.replace("<str:user_id>", ids["user"]).replace("<str:tag_id>", ids["tag"])
    return f"{API}/{route}"


PROTECTED = [p for p in urlpatterns if p.name not in PUBLIC]


@pytest.mark.parametrize("pattern", PROTECTED, ids=lambda p: p.name)
@pytest.mark.parametrize("method", ["get", "post", "put", "patch", "delete"])
def test_every_protected_route_needs_sign_in(anon, ids, pattern, method):
    response = getattr(anon, method)(concrete_path(pattern, ids))
    assert response.status_code in (401, 405), (pattern.name, method, response.status_code)
    if response.status_code == 401:
        assert response.json()["code"] == "not_authenticated"


# Writes a Reader must never be able to make (method, route name, body).
READER_FORBIDDEN = [
    ("post", "cases", {"title": "x"}),
    ("patch", "case", {"title": "x"}),
    ("delete", "case", None),
    ("post", "case-tags", {"tag": "TAG"}),
    ("delete", "case-tag", None),
    ("get", "cases-deleted", None),
    ("put", "user-role", {"role": "admin"}),
    ("get", "user-history", None),
    ("post", "user-tags", {"tag": "TAG"}),
    ("post", "projects", {"name": "x"}),
    ("patch", "project", {"name": "x"}),
    ("delete", "project", None),
    ("post", "project-member", None),
    ("post", "project-tags", {"tag": "TAG"}),
    ("post", "tags", {"name": "x"}),
    ("patch", "tag", {"name": "x"}),
    ("post", "tag-categories", {"name": "x"}),
    ("patch", "tag-category", {"name": "x"}),
    ("post", "attributes", {"entity_type": "case", "key": "k", "label": "l", "data_type": "text"}),
    ("delete", "attribute", None),
    ("get", "attribute-usage", None),
    ("post", "case-step", {"step": "TAG", "expected_version": 1}),
]

# Admin-only writes a Creator must not make either.
CREATOR_FORBIDDEN = [
    case
    for case in READER_FORBIDDEN
    if case[1] not in {"cases", "case-tags", "case-tag", "case-step", "tags"}
    and not (case[1] == "case" and case[0] == "patch")
]


def by_name(name):
    return next(p for p in urlpatterns if p.name == name)


def run(client, ids, method, name, body):
    if body and body.get("tag") == "TAG":
        body = {"tag": ids["tag"]}
    if body and body.get("step") == "TAG":
        body = {**body, "step": ids["tag"]}
    return getattr(client, method)(concrete_path(by_name(name), ids), body)


@pytest.mark.parametrize(("method", "name", "body"), READER_FORBIDDEN, ids=lambda v: str(v))
def test_reader_is_refused(reader, ids, method, name, body):
    response = run(client_for(reader), ids, method, name, body)
    assert response.status_code == 403, response.content
    assert response.json()["code"] == "permission_denied"


@pytest.mark.parametrize(("method", "name", "body"), CREATOR_FORBIDDEN, ids=lambda v: str(v))
def test_creator_is_refused(creator, ids, method, name, body):
    response = run(client_for(creator), ids, method, name, body)
    assert response.status_code == 403, response.content


@pytest.mark.parametrize(("method", "name", "body"), READER_FORBIDDEN, ids=lambda v: str(v))
def test_deactivated_admin_is_refused(admin, make_user, ids, method, name, body):
    from accounts.models import Role, User

    make_user(Role.ADMIN)  # keep an active Admin
    client = client_for(admin)
    User.objects.filter(pk=admin.pk).update(is_active=False)
    response = run(client, ids, method, name, body)
    assert response.status_code in (401, 403)
