"""Write and read the audit trail."""

from __future__ import annotations

from typing import Any

from core.entities import EntityType

from .diff import to_jsonable
from .models import Action, AuditEvent

HISTORY_MAX_LIMIT = 500


def record_event(
    *,
    entity_type: str,
    entity_public_id: str,
    action: str,
    actor,
    changes: dict[str, Any] | None = None,
    entity_version: int | None = None,
) -> AuditEvent:
    """Append one audit event. Call inside the transaction of the change."""
    return AuditEvent.objects.create(
        entity_type=EntityType(entity_type),
        entity_public_id=entity_public_id,
        entity_version=entity_version,
        action=Action(action),
        actor=actor,
        actor_public_id=actor.public_id,
        changes={k: to_jsonable(v) for k, v in (changes or {}).items()},
    )


def history(entity_type: str, entity_public_id: str, *, limit: int = 100) -> list[AuditEvent]:
    """Newest-first events for one record (also works after a case is deleted)."""
    limit = max(1, min(int(limit), HISTORY_MAX_LIMIT))
    return list(
        AuditEvent.objects.filter(
            entity_type=EntityType(entity_type), entity_public_id=entity_public_id
        ).select_related("actor")[:limit]
    )
