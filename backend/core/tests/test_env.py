import pytest
from django.core.exceptions import ImproperlyConfigured

from athena.config import env


class TestGetStr:
    def test_returns_trimmed_value(self):
        assert env.get_str("X", env={"X": "  hello "}) == "hello"

    def test_returns_default_when_missing(self):
        assert env.get_str("X", "fallback", env={}) == "fallback"

    def test_blank_is_treated_as_missing(self):
        assert env.get_str("X", "fallback", env={"X": "   "}) == "fallback"

    def test_required_missing_raises(self):
        with pytest.raises(ImproperlyConfigured, match="X is not set"):
            env.get_str("X", env={})

    def test_reads_os_environ_by_default(self, monkeypatch):
        monkeypatch.setenv("ATHENA_TEST_VAR", "from-os")
        assert env.get_str("ATHENA_TEST_VAR") == "from-os"


class TestGetBool:
    @pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "on", " On "])
    def test_truthy(self, raw):
        assert env.get_bool("B", env={"B": raw}) is True

    @pytest.mark.parametrize("raw", ["0", "false", "no", "off", "OFF"])
    def test_falsy(self, raw):
        assert env.get_bool("B", True, env={"B": raw}) is False

    def test_default_when_missing_or_blank(self):
        assert env.get_bool("B", True, env={}) is True
        assert env.get_bool("B", False, env={"B": ""}) is False

    @pytest.mark.parametrize("raw", ["maybe", "2", "tru"])
    def test_ambiguous_raises(self, raw):
        with pytest.raises(ImproperlyConfigured, match="must be a boolean"):
            env.get_bool("B", env={"B": raw})


class TestGetInt:
    def test_parses(self):
        assert env.get_int("I", env={"I": " 42 "}) == 42

    def test_default(self):
        assert env.get_int("I", 7, env={}) == 7

    def test_required_missing_raises(self):
        with pytest.raises(ImproperlyConfigured, match="is not set"):
            env.get_int("I", env={})

    def test_non_integer_raises(self):
        with pytest.raises(ImproperlyConfigured, match="must be an integer"):
            env.get_int("I", env={"I": "4.2"})

    def test_below_minimum_raises(self):
        with pytest.raises(ImproperlyConfigured, match=">= 1"):
            env.get_int("I", env={"I": "0"}, minimum=1)

    def test_above_maximum_raises(self):
        with pytest.raises(ImproperlyConfigured, match="<= 10"):
            env.get_int("I", env={"I": "11"}, maximum=10)

    def test_bounds_are_inclusive(self):
        assert env.get_int("I", env={"I": "10"}, minimum=10, maximum=10) == 10

    def test_default_is_also_bounds_checked(self):
        with pytest.raises(ImproperlyConfigured):
            env.get_int("I", 0, minimum=1, env={})


class TestGetList:
    def test_splits_and_trims(self):
        assert env.get_list("L", env={"L": "a, b ,,c"}) == ["a", "b", "c"]

    def test_default_copy(self):
        default = ["x"]
        result = env.get_list("L", default, env={})
        assert result == ["x"]
        result.append("y")
        assert default == ["x"]

    def test_missing_without_default_is_empty(self):
        assert env.get_list("L", env={}) == []


class TestGetChoice:
    def test_valid_choice_case_insensitive(self):
        assert env.get_choice("C", ("a", "b"), "a", env={"C": "B"}) == "b"

    def test_default(self):
        assert env.get_choice("C", ("a", "b"), "a", env={}) == "a"

    def test_invalid_choice_raises(self):
        with pytest.raises(ImproperlyConfigured, match="must be one of a, b"):
            env.get_choice("C", ("a", "b"), "a", env={"C": "z"})

    def test_invalid_default_is_programming_error(self):
        with pytest.raises(ValueError):
            env.get_choice("C", ("a", "b"), "z", env={})
