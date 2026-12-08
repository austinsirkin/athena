"""Every list endpoint runs a fixed number of queries however many rows it
returns (no N+1), so pages stay fast as the data grows."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.models import Role
from attributes.services import define_attribute
from cases.services import create_case
from cases.testing import walk_to
from projects.services import create_project
from projects.workflows import steps
from tagging.services import apply_tag, create_tag

from .conftest import API, client_for

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(admin, creator, workflow, make_user):
    project = create_project(admin, name="Cardiology", workflow=workflow.public_id)
    define_attribute(admin, entity_type="case", key="dose", label="Dose", data_type="number")
    urgent = create_tag(creator, name="Urgent")

    made = iter(range(10_000))

    def grow(n: int):
        for _ in range(n):
            i = next(made)
            case = create_case(
                creator,
                title=f"Case {i}",
                project=project.public_id,
                assignee=creator.public_id,
                attributes={"dose": i},
            )
            apply_tag(creator, "case", case.public_id, urgent.public_id)
            walk_to(creator, case, steps(workflow)[1])
            make_user(Role.READER, name=f"Person {i}")
            create_project(admin, name=f"Project {i}", workflow=workflow.public_id)
            create_tag(creator, name=f"Tag {i}")
        return case

    return {"project": project, "grow": grow}


def count(client, url: str) -> int:
    with CaptureQueriesContext(connection) as queries:
        response = client.get(url)
    assert response.status_code == 200, response.content
    return len(queries)


def urls(world, case) -> list[str]:
    project = world["project"].public_id
    return [
        f"{API}/cases?q=Case",
        f"{API}/cases/latest",
        f"{API}/cases/recent",
        f"{API}/cases/{case.public_id}",
        f"{API}/cases/{case.public_id}/history",
        f"{API}/users",
        f"{API}/users/recent",
        f"{API}/projects",
        f"{API}/projects/{project}",
        f"{API}/projects/{project}/board",
        f"{API}/tags",
        f"{API}/tag-categories",
        f"{API}/attributes?entity=case",
    ]


def test_list_endpoints_use_a_fixed_number_of_queries(world, admin, creator):
    client = client_for(admin)
    case = world["grow"](2)
    small = {url: count(client, url) for url in urls(world, case)}
    world["grow"](10)
    large = {url: count(client, url) for url in urls(world, case)}
    grew = {url: (small[url], large[url]) for url in small if large[url] > small[url]}
    assert grew == {}
