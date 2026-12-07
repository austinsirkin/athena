"""API test helpers: signed-in clients for each role, CSRF-enforcing clients,
and a clean rate-limit cache per test."""

from __future__ import annotations

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import Role

API = "/api/v1"


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def anon():
    return APIClient()


@pytest.fixture
def csrf_client():
    """A client that enforces CSRF like a browser would."""
    return APIClient(enforce_csrf_checks=True)


def client_for(user) -> APIClient:
    client = APIClient()
    client.force_login(user)
    return client


@pytest.fixture
def as_admin(admin):
    return client_for(admin)


@pytest.fixture
def as_creator(creator):
    return client_for(creator)


@pytest.fixture
def as_reader(reader):
    return client_for(reader)


@pytest.fixture
def client_as():
    return client_for


@pytest.fixture
def roles():
    return Role
