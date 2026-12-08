import pytest

from core import ids


@pytest.mark.parametrize("kind", sorted(ids.PREFIXES))
def test_generated_ids_are_well_formed_and_typed(kind):
    value = ids.generate_public_id(kind)
    assert len(value) == ids.PUBLIC_ID_LENGTH
    assert value[0] == ids.PREFIXES[kind]
    assert set(value[1:]) <= set(ids.ALPHABET)
    assert ids.is_valid_public_id(value)
    assert ids.is_valid_public_id(value, kind)


def test_ids_avoid_ambiguous_letters():
    sample = "".join(ids.generate_public_id("case")[1:] for _ in range(500))
    assert not set(sample) & set("ILOU")


def test_ids_are_unique_in_practice():
    assert len({ids.generate_public_id("case") for _ in range(10_000)}) == 10_000


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError, match="unknown public id kind"):
        ids.generate_public_id("invoice")


@pytest.mark.parametrize(
    "value",
    [
        None,
        123,
        "",
        "C123",
        "c0123456789",
        "C01234567890",
        "CIIIIIIIIII",
        "C01234-6789",
        "C0123456789\n",
    ],
)
def test_invalid_ids(value):
    assert ids.is_valid_public_id(value) is False


def test_kind_mismatch_is_invalid():
    assert ids.is_valid_public_id(ids.generate_public_id("user"), "case") is False


def test_normalize_trims_and_uppercases():
    value = ids.generate_public_id("case")
    assert ids.normalize_public_id(f"  {value.lower()} ") == value
    assert ids.normalize_public_id("not an id") is None
    assert ids.normalize_public_id(42) is None


@pytest.mark.parametrize(
    "factory,prefix",
    [
        (ids.new_case_id, "C"),
        (ids.new_user_id, "U"),
        (ids.new_project_id, "P"),
        (ids.new_tag_id, "T"),
        (ids.new_tag_category_id, "G"),
        (ids.new_attribute_id, "A"),
    ],
)
def test_model_default_factories(factory, prefix):
    assert factory().startswith(prefix)
