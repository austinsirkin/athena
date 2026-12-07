"""Per-account sign-in lockout.

After ``MAX_FAILURES`` wrong passwords within ``WINDOW`` the account (really:
the email address typed, whether or not an account exists) is locked for
``LOCK_DURATION``. While locked, the password is not even checked, so
guessing cannot continue. A successful sign-in clears the counter.

State lives in PostgreSQL rather than a per-process cache, so the limit holds
across every app pod and survives restarts. Per-IP request rates are limited
separately by the API's throttles.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import LoginLockout, email_index_for

DEFAULT_MAX_FAILURES = 5
DEFAULT_WINDOW_SECONDS = 15 * 60
DEFAULT_LOCK_SECONDS = 15 * 60


@dataclass(frozen=True)
class LockoutPolicy:
    max_failures: int
    window: timedelta
    lock_duration: timedelta


def policy() -> LockoutPolicy:
    return LockoutPolicy(
        max_failures=getattr(settings, "ATHENA_LOGIN_MAX_FAILURES", DEFAULT_MAX_FAILURES),
        window=timedelta(
            seconds=getattr(settings, "ATHENA_LOGIN_WINDOW_SECONDS", DEFAULT_WINDOW_SECONDS)
        ),
        lock_duration=timedelta(
            seconds=getattr(settings, "ATHENA_LOGIN_LOCK_SECONDS", DEFAULT_LOCK_SECONDS)
        ),
    )


def lockout_key(email: str) -> str:
    """The email's blind index: no PII stored, same key as the login lookup."""
    return email_index_for(email)


def seconds_remaining(locked_until: datetime | None, now: datetime) -> int:
    if locked_until is None or locked_until <= now:
        return 0
    return max(1, int((locked_until - now).total_seconds() + 0.999))


def locked_for(email: str, *, now: datetime | None = None) -> int:
    """Seconds until ``email`` may try again; 0 when not locked."""
    now = now or timezone.now()
    row = LoginLockout.objects.filter(key=lockout_key(email)).only("locked_until").first()
    return seconds_remaining(row.locked_until if row else None, now)


def next_state(row: LoginLockout, now: datetime, rules: LockoutPolicy) -> None:
    """Apply one failure to ``row`` in place (pure apart from the row)."""
    if row.window_started_at is None or now - row.window_started_at > rules.window:
        row.window_started_at = now
        row.failures = 0
    row.failures += 1
    if row.failures >= rules.max_failures:
        row.locked_until = now + rules.lock_duration
        row.failures = 0
        row.window_started_at = now


@transaction.atomic
def record_failure(email: str, *, now: datetime | None = None) -> int:
    """Count a wrong password; return seconds locked (0 if not locked yet)."""
    now = now or timezone.now()
    row, _ = LoginLockout.objects.select_for_update().get_or_create(
        key=lockout_key(email), defaults={"window_started_at": now}
    )
    next_state(row, now, policy())
    row.save()
    return seconds_remaining(row.locked_until, now)


def clear(email: str) -> None:
    LoginLockout.objects.filter(key=lockout_key(email)).delete()
