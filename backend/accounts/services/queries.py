"""Reading users: the Permissions page list and user search."""

from __future__ import annotations

from core import crypto
from core.entities import EntityType
from core.ids import normalize_public_id
from core.registry import get_entity
from core.text import normalize_search_query

from ..models import NAME_TOKENS_CONTEXT, Role, User, email_index_for

RECENT_USERS_LIMIT = 20
SEARCH_MAX_LIMIT = 50
# Upper bound on rows decrypted per search; keeps worst-case cost fixed.
SEARCH_CANDIDATE_LIMIT = 500


def get_user(public_id: str) -> User:
    return get_entity(EntityType.USER, public_id)


def find_user_by_email(email: object) -> User | None:
    if not isinstance(email, str) or not email.strip():
        return None
    return User.objects.filter(email_index=email_index_for(email)).first()


def recent_users(*, limit: int = RECENT_USERS_LIMIT, role: str | None = None) -> list[User]:
    queryset = User.objects.order_by("-date_joined", "-id")
    if role is not None:
        queryset = queryset.filter(role=Role(role))
    return list(queryset[: max(1, min(limit, SEARCH_MAX_LIMIT))])


def search_users(query: object = "", *, role: str | None = None, limit: int = 20) -> list[User]:
    """Match by exact public id, exact email, or a fragment of the name;
    optionally restricted to a role. Newest users first."""
    limit = max(1, min(int(limit), SEARCH_MAX_LIMIT))
    q = normalize_search_query(query)
    base = User.objects.order_by("-date_joined", "-id")
    if role is not None:
        base = base.filter(role=Role(role))
    if not q:
        return list(base[:limit]) if role is not None else []
    public_id = normalize_public_id(q)
    if public_id:
        exact = list(base.filter(public_id=public_id)[:1])
        if exact:
            return exact
    if "@" in q:
        return list(base.filter(email_index=email_index_for(q))[:1])
    tokens = crypto.query_tokens(q, context=NAME_TOKENS_CONTEXT)
    if not tokens:
        return []
    candidates = base.filter(name_search_tokens__contains=tokens)[:SEARCH_CANDIDATE_LIMIT]
    return [u for u in candidates if crypto.matches(q, u.display_name)][:limit]
