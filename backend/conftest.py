"""Shared fixtures for every app's tests (real PostgreSQL, see settings/test.py)."""

from __future__ import annotations

import io
import itertools

import pytest
from PIL import Image

from accounts.models import Role
from accounts.services.registration import create_user_record
from tagging.testing import review_workflow

PASSWORD = "correct-horse-battery-staple-42"
_counter = itertools.count(1)


@pytest.fixture
def make_user(db):
    def _make(
        role: str = Role.READER, *, email: str | None = None, name: str | None = None, **extra
    ):
        n = next(_counter)
        return create_user_record(
            email=email or f"user{n}@example.org",
            password=PASSWORD,
            display_name=name or f"Test User {n}",
            role=role,
            **extra,
        )

    return _make


@pytest.fixture
def admin(make_user):
    return make_user(Role.ADMIN, name="Ada Admin")


@pytest.fixture
def creator(make_user):
    return make_user(Role.CREATOR, name="Cora Creator")


@pytest.fixture
def reader(make_user):
    return make_user(Role.READER, name="Rex Reader")


def image_bytes(fmt: str = "PNG", size=(300, 200), color=(10, 120, 110), **save_kwargs) -> bytes:
    buffer = io.BytesIO()
    mode = "RGB" if fmt in ("JPEG",) else "RGBA"
    Image.new(mode, size, color).save(buffer, format=fmt, **save_kwargs)
    return buffer.getvalue()


@pytest.fixture
def png_bytes() -> bytes:
    return image_bytes()


@pytest.fixture
def workflow(admin):
    return review_workflow(admin)
