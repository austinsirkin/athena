"""Hooks that prepare a fresh installation when the first account signs up."""

from __future__ import annotations

import pytest

from accounts.models import User
from accounts.services import registration
from accounts.services.registration import (
    first_admin_hooks,
    on_first_admin,
    register_user,
    remove_first_admin_hook,
)

pytestmark = pytest.mark.django_db
STRONG = "a-long-and-unusual-passphrase-9"


def sign_up(n: int) -> User:
    return register_user(email=f"u{n}@example.org", password=STRONG, display_name=f"User {n}")


@pytest.fixture
def calls():
    seen: list[User] = []

    def hook(admin):
        seen.append(admin)

    on_first_admin(hook)
    yield seen
    remove_first_admin_hook(hook)


def test_hook_runs_for_the_first_account_only(calls):
    first = sign_up(1)
    sign_up(2)
    assert calls == [first]


def test_register_is_idempotent_and_remove_is_safe():
    def hook(admin):
        return None

    on_first_admin(hook)
    on_first_admin(hook)
    assert first_admin_hooks().count(hook) == 1
    remove_first_admin_hook(hook)
    remove_first_admin_hook(hook)
    assert hook not in first_admin_hooks()


def test_failing_hook_undoes_the_sign_up():
    def broken(admin):
        raise RuntimeError("boom")

    on_first_admin(broken)
    try:
        with pytest.raises(RuntimeError):
            sign_up(1)
    finally:
        remove_first_admin_hook(broken)
    assert not User.objects.exists()


def test_projects_registers_the_starter_workflow_hook():
    from projects.starter import prepare_installation

    assert prepare_installation in registration.first_admin_hooks()
