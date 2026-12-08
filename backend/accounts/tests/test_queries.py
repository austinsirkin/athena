import pytest

from accounts.models import Role
from accounts.services.queries import find_user_by_email, get_user, recent_users, search_users
from core.exceptions import NotFound

pytestmark = pytest.mark.django_db


@pytest.fixture
def people(make_user):
    return {
        "grace": make_user(Role.ADMIN, email="grace@navy.mil", name="Grace Hopper"),
        "ada": make_user(Role.CREATOR, email="ada@example.org", name="Ada Lovelace"),
        "alan": make_user(Role.READER, email="alan@example.org", name="Alan Turing"),
    }


def ids(users):
    return [u.public_id for u in users]


def test_recent_users_newest_first_and_capped(make_user):
    made = [make_user() for _ in range(25)]
    recent = recent_users()
    assert len(recent) == 20
    assert ids(recent) == ids(reversed(made))[:20]


def test_recent_users_by_role(people):
    assert ids(recent_users(role="creator")) == [people["ada"].public_id]


def test_search_by_exact_public_id_any_case(people):
    target = people["alan"]
    assert ids(search_users(target.public_id.lower())) == [target.public_id]


def test_search_by_exact_email(people):
    assert ids(search_users("ADA@example.org")) == [people["ada"].public_id]


@pytest.mark.parametrize(
    "query,expected",
    [
        ("hop", ["grace"]),
        ("HOPPER", ["grace"]),
        ("love", ["ada"]),
        ("a", ["alan", "ada"]),  # 1-2 chars: word prefixes
        ("tu", ["alan"]),
        ("ing", ["alan"]),
        ("ce ho", ["grace"]),  # spans the space
        ("zzz", []),
    ],
)
def test_search_by_name_fragment(people, query, expected):
    assert ids(search_users(query)) == [people[k].public_id for k in expected]


def test_short_fragment_inside_a_word_does_not_match(people):
    assert search_users("op") == []


def test_search_with_role_filter(people):
    assert ids(search_users("a", role="creator")) == [people["ada"].public_id]
    assert ids(search_users("", role="reader")) == [people["alan"].public_id]


def test_blank_search_without_filter_returns_nothing(people):
    assert search_users("") == []
    assert search_users(None) == []


@pytest.mark.parametrize("query", ["' OR 1=1 --", "%", "_", "\x00", "a" * 1000, "<img src=x>"])
def test_hostile_queries_are_harmless(people, query):
    assert isinstance(search_users(query), list)


def test_limit_is_clamped(make_user):
    for n in range(5):
        make_user(name=f"Same Name {n}")
    assert len(search_users("same", limit=2)) == 2
    assert len(search_users("same", limit=-5)) == 1


def test_get_user_and_find_by_email(people):
    assert get_user(people["ada"].public_id) == people["ada"]
    assert find_user_by_email("ada@EXAMPLE.org") == people["ada"]
    assert find_user_by_email("") is None
    assert find_user_by_email(None) is None
    with pytest.raises(NotFound):
        get_user("U0000000000")
