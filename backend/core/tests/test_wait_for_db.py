from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command

from core.health import CheckResult


@pytest.mark.django_db
def test_succeeds_against_real_database():
    out = StringIO()
    call_command("wait_for_db", "--attempts", "1", stdout=out)
    assert "Database is available" in out.getvalue()


def test_fails_gracefully_when_database_never_comes_up():
    down = CheckResult("database", False, "unavailable")
    with (
        mock.patch("core.management.commands.wait_for_db.check_database", return_value=down),
        mock.patch("core.health.time.sleep"),
        pytest.raises(CommandError, match="not reachable after 2 attempts"),
    ):
        call_command("wait_for_db", "--attempts", "2", "--delay", "0")


def test_invalid_arguments_become_command_error():
    with pytest.raises(CommandError, match="attempts must be >= 1"):
        call_command("wait_for_db", "--attempts", "0")
