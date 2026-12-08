"""Test helpers for putting cases at a review step the way users do."""

from __future__ import annotations

from tagging.services import apply_tag

from .review import active_steps, order_key


def walk_to(actor, case, step) -> None:
    """Move ``case`` through every active step of ``step``'s workflow up to
    and including ``step``, one at a time (``actor`` must be an Admin to
    reach the last step)."""
    for each in active_steps(step.category):
        if order_key(each) > order_key(step):
            break
        apply_tag(actor, "case", case.public_id, each.public_id)
    case.refresh_from_db()
