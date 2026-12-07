"""Health checks as small pure functions.

Each check returns a ``CheckResult`` and never raises, so callers (HTTP
probes, management commands, or a future serverless handler) can decide how
to report failure without try/except boilerplate.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from django.db import DatabaseError, connections

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict[str, object]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


def check_database(alias: str = "default") -> CheckResult:
    """Run ``SELECT 1`` on the given connection."""
    try:
        with connections[alias].cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
    except DatabaseError as exc:
        # Log the real error server-side; expose only a generic message.
        logger.warning("Database health check failed: %s", exc.__class__.__name__)
        return CheckResult("database", False, "unavailable")
    except Exception:  # noqa: BLE001 - a probe must never crash the worker
        logger.exception("Unexpected error in database health check")
        return CheckResult("database", False, "error")
    if row != (1,):
        return CheckResult("database", False, "unexpected response")
    return CheckResult("database", True, "ok")


_migrations_applied = False


def check_migrations(alias: str = "default") -> CheckResult:
    """Healthy when every migration shipped with this code is applied.

    Keeps new pods out of rotation until the migration Job has finished.
    Once true it stays true for the life of the process (code cannot gain
    migrations at runtime), so the migration graph is loaded at most until
    the first success.
    """
    global _migrations_applied
    if _migrations_applied:
        return CheckResult("migrations", True, "ok")
    from django.db.migrations.executor import MigrationExecutor

    try:
        connection = connections[alias]
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except DatabaseError as exc:
        logger.warning("Migration check failed: %s", exc.__class__.__name__)
        return CheckResult("migrations", False, "unavailable")
    except Exception:  # noqa: BLE001 - a probe must never crash the worker
        logger.exception("Unexpected error in migration check")
        return CheckResult("migrations", False, "error")
    if pending:
        return CheckResult("migrations", False, f"{len(pending)} pending")
    _migrations_applied = True
    return CheckResult("migrations", True, "ok")


def run_checks(checks: list[Callable[[], CheckResult]]) -> tuple[bool, list[CheckResult]]:
    """Run every check; overall status is healthy only if all pass."""
    results = [check() for check in checks]
    return all(result.ok for result in results), results


def wait_until_healthy(
    check: Callable[[], CheckResult],
    attempts: int,
    delay_seconds: float,
    sleep: Callable[[float], None] = time.sleep,
) -> CheckResult:
    """Retry ``check`` up to ``attempts`` times with linear back-off."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    if delay_seconds < 0:
        raise ValueError("delay_seconds must be >= 0")
    result = check()
    for attempt in range(1, attempts):
        if result.ok:
            break
        sleep(delay_seconds * attempt)
        result = check()
    return result
