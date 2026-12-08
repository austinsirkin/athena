"""Rules other modules attach to step changes.

A *step change* is any change to which tag of an exclusive category a record
holds: a case moving from "Triage" to "Clinical review", getting its first
step, or losing its step. Every path that changes tags (apply, remove, the
edit form's tag set, creating a case, a board move) reports each step change
here before it is written, inside the same transaction, so a rule that
raises stops the whole change.

The tagging module knows nothing about what the steps mean. Modules that do
(``cases.review`` enforces the review order) register a rule in their
``AppConfig.ready``. A rule is a plain function taking a ``StepChange``; it
returns nothing and raises an ``AthenaError`` to refuse.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from accounts.models import User
from core.entities import EntityType

from .models import Tag, TagCategory


@dataclass(frozen=True)
class StepChange:
    actor: User
    entity_type: EntityType
    entity: Any
    category: TagCategory
    old: Tag | None
    new: Tag | None
    field: str = "tags"


Rule = Callable[[StepChange], None]

_rules: list[Rule] = []


def register(rule: Rule) -> Rule:
    """Add ``rule`` (once). Usable as a decorator."""
    if rule not in _rules:
        _rules.append(rule)
    return rule


def unregister(rule: Rule) -> None:
    if rule in _rules:
        _rules.remove(rule)


def registered() -> tuple[Rule, ...]:
    return tuple(_rules)


def check(change: StepChange) -> None:
    """Run every rule; the first that raises refuses the change."""
    if change.old == change.new:
        return
    for rule in _rules:
        rule(change)
