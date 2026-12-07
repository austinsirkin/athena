"""Who may call an endpoint.

Every check re-reads the caller from the database (``require_role``), so a
role change or deactivation applies on the very next request, even with an
old session. The service layer checks again before any write; these classes
give fast, uniform answers at the edge and document the rule in OpenAPI.
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission

from accounts.models import Role
from accounts.permissions import require_role

from .security import enforce_csrf


class ActiveUser(BasePermission):
    """Signed in and active (any role). Stores the fresh user on the request."""

    minimum_role = Role.READER

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not getattr(user, "is_authenticated", False):
            return False  # DRF answers 401 via the authenticator
        request.athena_actor = require_role(user, self.minimum_role)
        return True


class CreatorOrAbove(ActiveUser):
    minimum_role = Role.CREATOR


class AdminOnly(ActiveUser):
    minimum_role = Role.ADMIN


class CsrfProtected(BasePermission):
    """Enforce CSRF even when signed out (sign-up, sign-in, sign-out)."""

    def has_permission(self, request, view) -> bool:
        if request.method not in ("GET", "HEAD", "OPTIONS", "TRACE"):
            enforce_csrf(request)
        return True
