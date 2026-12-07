from unittest import mock

import pytest
from django.db import OperationalError

from core import health
from core.health import CheckResult, check_database, run_checks, wait_until_healthy


@pytest.mark.django_db
def test_check_database_ok_against_real_postgres():
    assert check_database() == CheckResult("database", True, "ok")


def _cursor_returning(row=None, error=None):
    cursor = mock.MagicMock()
    if error is not None:
        cursor.execute.side_effect = error
    cursor.fetchone.return_value = row
    conn = mock.MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return {"default": conn}


def test_check_database_reports_operational_error_without_leaking_detail():
    fake = _cursor_returning(error=OperationalError("password authentication failed"))
    with mock.patch.object(health, "connections", fake):
        result = check_database()
    assert result == CheckResult("database", False, "unavailable")
    assert "password" not in result.detail


def test_check_database_never_raises_on_unexpected_error():
    fake = _cursor_returning(error=RuntimeError("boom"))
    with mock.patch.object(health, "connections", fake):
        assert check_database() == CheckResult("database", False, "error")


def test_check_database_flags_unexpected_row():
    fake = _cursor_returning(row=(0,))
    with mock.patch.object(health, "connections", fake):
        assert check_database().detail == "unexpected response"


def test_run_checks_all_ok():
    ok, results = run_checks([lambda: CheckResult("a", True), lambda: CheckResult("b", True)])
    assert ok is True
    assert [r.name for r in results] == ["a", "b"]


def test_run_checks_any_failure_fails_overall():
    ok, _ = run_checks([lambda: CheckResult("a", True), lambda: CheckResult("b", False)])
    assert ok is False


def test_run_checks_empty_is_healthy():
    assert run_checks([]) == (True, [])


class TestWaitUntilHealthy:
    def test_returns_immediately_when_healthy(self):
        sleep = mock.Mock()
        result = wait_until_healthy(lambda: CheckResult("x", True), 5, 1.0, sleep)
        assert result.ok
        sleep.assert_not_called()

    def test_retries_then_succeeds_with_linear_backoff(self):
        outcomes = iter([False, False, True])
        sleep = mock.Mock()
        result = wait_until_healthy(lambda: CheckResult("x", next(outcomes)), 5, 0.5, sleep)
        assert result.ok
        assert sleep.call_args_list == [mock.call(0.5), mock.call(1.0)]

    def test_gives_up_after_attempts(self):
        calls = mock.Mock(return_value=CheckResult("x", False))
        sleep = mock.Mock()
        result = wait_until_healthy(calls, 3, 0, sleep)
        assert not result.ok
        assert calls.call_count == 3
        assert sleep.call_count == 2

    @pytest.mark.parametrize("attempts,delay", [(0, 1.0), (1, -1.0)])
    def test_invalid_arguments(self, attempts, delay):
        with pytest.raises(ValueError):
            wait_until_healthy(lambda: CheckResult("x", True), attempts, delay)


class TestCheckMigrations:
    @pytest.fixture(autouse=True)
    def _reset_cache(self, monkeypatch):
        monkeypatch.setattr(health, "_migrations_applied", False)

    @pytest.mark.django_db
    def test_ok_when_fully_migrated_and_cached(self):
        assert health.check_migrations() == CheckResult("migrations", True, "ok")
        with mock.patch("django.db.migrations.executor.MigrationExecutor") as executor:
            assert health.check_migrations().ok
        executor.assert_not_called()

    def _executor_with_plan(self, plan=None, error=None):
        executor = mock.MagicMock()
        if error is not None:
            executor.migration_plan.side_effect = error
        else:
            executor.migration_plan.return_value = plan
        return mock.patch("django.db.migrations.executor.MigrationExecutor", return_value=executor)

    def test_pending_migrations_are_not_ready_and_not_cached(self):
        with self._executor_with_plan(plan=[("app", "0001"), ("app", "0002")]):
            assert health.check_migrations() == CheckResult("migrations", False, "2 pending")
        assert health._migrations_applied is False

    def test_database_error_is_reported(self):
        with self._executor_with_plan(error=OperationalError("down")):
            assert health.check_migrations() == CheckResult("migrations", False, "unavailable")

    def test_unexpected_error_never_raises(self):
        with self._executor_with_plan(error=RuntimeError("boom")):
            assert health.check_migrations() == CheckResult("migrations", False, "error")
