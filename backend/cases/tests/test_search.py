import pytest

from attributes.services import define_attribute
from cases import queries
from cases.services import create_case, update_case
from core.exceptions import NotFound
from projects.services import create_project
from tagging.services import create_tag
from tagging.testing import review_workflow_id

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(admin, creator, reader):
    define_attribute(admin, entity_type="case", key="ward", label="Ward", data_type="text")
    project = create_project(admin, workflow=review_workflow_id(admin), name="Cardiology")
    urgent, peds = create_tag(admin, name="Urgent"), create_tag(admin, name="Pediatrics")
    cases = {
        "chest": create_case(
            creator,
            title="Chest pain follow-up",
            description="ECG normal",
            project=project.public_id,
            assignee=reader.public_id,
            tags=[urgent.public_id],
        ),
        "fever": create_case(
            creator,
            title="Fever in child",
            tags=[urgent.public_id, peds.public_id],
            attributes={"ward": "Rosewood"},
        ),
        "rash": create_case(admin, title="Rash 100% resolved_ok", description="itchy"),
    }
    return {"project": project, "urgent": urgent, "peds": peds, **cases}


def titles(results):
    return [c.title for c in results]


def test_exact_id_wins(world):
    target = world["fever"]
    assert titles(queries.search_cases(f" {target.public_id.lower()} ")) == ["Fever in child"]


def test_id_prefix_matches_and_ranks_first(world):
    target = world["rash"]
    results = queries.search_cases(target.public_id[:6])
    assert results and results[0] == target


@pytest.mark.parametrize(
    "query,expected",
    [
        ("c", ["Chest pain follow-up"]),  # 1 char: title prefix only
        ("fe", ["Fever in child"]),
        ("pain", ["Chest pain follow-up"]),  # fragment in title
        ("ecg", ["Chest pain follow-up"]),  # fragment in description
        ("rosew", ["Fever in child"]),  # fragment in a custom field
        ("100%", ["Rash 100% resolved_ok"]),  # LIKE wildcards are literal
        ("d_o", ["Rash 100% resolved_ok"]),
        ("%", []),
        ("zzz", []),
    ],
)
def test_text_search(world, query, expected):
    assert titles(queries.search_cases(query)) == expected


def test_title_prefix_ranks_above_fragment(world, creator):
    create_case(creator, title="Something about chest")
    assert titles(queries.search_cases("chest")) == [
        "Chest pain follow-up",
        "Something about chest",
    ]


def test_tags_must_all_match(world):
    urgent, peds = world["urgent"].public_id, world["peds"].public_id
    assert sorted(titles(queries.search_cases(tags=[urgent]))) == [
        "Chest pain follow-up",
        "Fever in child",
    ]
    assert titles(queries.search_cases(tags=[urgent, peds])) == ["Fever in child"]


def test_combined_filters(world, reader, creator):
    project = world["project"].public_id
    urgent = world["urgent"].public_id
    assert titles(
        queries.search_cases("pain", tags=[urgent], project=project, assignee=reader.public_id)
    ) == ["Chest pain follow-up"]
    assert queries.search_cases("fever", project=project) == []
    assert sorted(titles(queries.search_cases(created_by=creator.public_id))) == [
        "Chest pain follow-up",
        "Fever in child",
    ]


def test_exact_id_still_respects_filters(world):
    assert queries.search_cases(world["rash"].public_id, project=world["project"].public_id) == []


def test_empty_search_returns_nothing(world):
    assert queries.search_cases("") == []
    assert queries.search_cases(None) == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tags": ["T0000000000"]},
        {"assignee": "U0000000000"},
        {"project": "nope"},
        {"created_by": "bad"},
    ],
)
def test_unknown_filter_ids_are_not_found(world, kwargs):
    with pytest.raises(NotFound):
        queries.search_cases(**kwargs)


@pytest.mark.parametrize(
    "query", ["'; DROP TABLE athena_case; --", "\x00", "a" * 5000, "<script>", "\\"]
)
def test_hostile_input_is_harmless(world, query):
    assert isinstance(queries.search_cases(query), list)
    assert queries.search_cases("chest")  # table still there


def test_limits(world, creator):
    for n in range(5):
        create_case(creator, title=f"Bulk {n}")
    assert len(queries.search_cases("bulk", limit=3)) == 3
    assert len(queries.search_cases("bulk", limit=10_000)) == 5


def test_dashboard_shows_ten_most_recent_of_mine(creator, reader, admin):
    mine = [create_case(creator, title=f"Mine {n}") for n in range(12)]
    create_case(admin, title="Not mine")
    assigned = create_case(admin, title="Assigned to me", assignee=creator.public_id)
    update_case(creator, mine[0].public_id, {"description": "bumped"})
    recent = queries.recent_cases_for_user(creator)
    assert len(recent) == 10
    assert titles(recent)[:2] == ["Mine 0", "Assigned to me"]
    assert "Not mine" not in titles(recent)
    assert list(queries.current_cases_for_user(creator)) == [assigned]


def test_id_prefix_detection():
    assert queries.looks_like_id_prefix("c7k")
    assert not queries.looks_like_id_prefix("c")
    assert not queries.looks_like_id_prefix("clinic")  # I and L are not in the id alphabet
    assert not queries.looks_like_id_prefix("p7k")  # project prefix, not a case


# --- latest cases (the cases page before a search) -----------------------------------


def test_latest_cases_are_everyones_newest_first(creator, admin):
    first = create_case(creator, title="first")
    second = create_case(admin, title="second")
    assert [c.public_id for c in queries.latest_cases()][:2] == [second.public_id, first.public_id]


@pytest.mark.parametrize(("limit", "expected"), [(1, 1), (0, 1), ("x", 3), (None, 3), (500, 3)])
def test_latest_cases_limit_is_clamped(creator, limit, expected):
    for n in range(3):
        create_case(creator, title=f"c{n}")
    assert len(queries.latest_cases(limit=limit)) == expected


def test_latest_cases_default_is_25(creator):
    for n in range(queries.LATEST_DEFAULT_LIMIT + 2):
        create_case(creator, title=f"c{n}")
    assert queries.LATEST_DEFAULT_LIMIT == 25
    assert len(queries.latest_cases()) == 25
