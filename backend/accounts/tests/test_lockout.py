"""Per-account sign-in lockout."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import LoginLockout
from accounts.services import lockout

RULES = lockout.LockoutPolicy(
    max_failures=3, window=timedelta(minutes=15), lock_duration=timedelta(minutes=10)
)
EMAIL = "nurse@example.org"


def fresh_row(now):
    return LoginLockout(key="0" * 64, failures=0, window_started_at=now)


def test_next_state_counts_then_locks():
    now = timezone.now()
    row = fresh_row(now)
    lockout.next_state(row, now, RULES)
    lockout.next_state(row, now, RULES)
    assert row.failures == 2 and row.locked_until is None
    lockout.next_state(row, now, RULES)
    assert row.locked_until == now + RULES.lock_duration
    assert row.failures == 0


def test_next_state_restarts_window_after_it_expires():
    start = timezone.now()
    row = fresh_row(start)
    lockout.next_state(row, start, RULES)
    lockout.next_state(row, start, RULES)
    later = start + RULES.window + timedelta(seconds=1)
    lockout.next_state(row, later, RULES)
    assert row.failures == 1 and row.window_started_at == later and row.locked_until is None


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (None, 0),
        (timedelta(seconds=-1), 0),
        (timedelta(0), 0),
        (timedelta(seconds=0.2), 1),
        (timedelta(seconds=30), 30),
    ],
)
def test_seconds_remaining(offset, expected):
    now = timezone.now()
    assert lockout.seconds_remaining(None if offset is None else now + offset, now) == expected


@pytest.mark.django_db
def test_record_failure_locks_and_clear_resets(settings):
    settings.ATHENA_LOGIN_MAX_FAILURES = 2
    assert lockout.record_failure(EMAIL) == 0
    assert lockout.locked_for(EMAIL) == 0
    assert lockout.record_failure(EMAIL) > 0
    assert lockout.locked_for(EMAIL) > 0
    lockout.clear(EMAIL)
    assert lockout.locked_for(EMAIL) == 0


@pytest.mark.django_db
def test_lock_expires(settings):
    settings.ATHENA_LOGIN_MAX_FAILURES = 1
    settings.ATHENA_LOGIN_LOCK_SECONDS = 60
    start = timezone.now()
    lockout.record_failure(EMAIL, now=start)
    assert lockout.locked_for(EMAIL, now=start + timedelta(seconds=59)) > 0
    assert lockout.locked_for(EMAIL, now=start + timedelta(seconds=61)) == 0


@pytest.mark.django_db
def test_key_is_case_insensitive_like_login():
    lockout.record_failure("Nurse@Example.org")
    assert LoginLockout.objects.get().key == lockout.lockout_key("nurse@example.org")


@pytest.mark.django_db
def test_database_refuses_non_hash_keys():
    from django.db import IntegrityError

    with pytest.raises(IntegrityError):
        LoginLockout.objects.create(key="nurse@example.org", window_started_at=timezone.now())
