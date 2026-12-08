"""Sign-up. The first account ever created becomes an Admin; every later
account starts as a Reader until an Admin promotes it.

Other modules can prepare a fresh installation for its first Admin (the
projects module adds a starter review workflow) by registering a hook with
``on_first_admin`` in their ``AppConfig.ready``. Hooks run inside the sign-up
transaction, so a hook that fails undoes the sign-up rather than leave a
half-prepared installation.
"""

from __future__ import annotations

from collections.abc import Callable

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import EmailValidator
from django.db import IntegrityError, connection, transaction

from audit.models import Action
from audit.services import record_event
from core import crypto
from core.entities import EntityType
from core.exceptions import Conflict, ValidationFailed
from core.text import clean_text

from ..models import NAME_TOKENS_CONTEXT, Role, User, email_index_for

EMAIL_MAX_LENGTH = 254
NAME_MAX_LENGTH = 100
PASSWORD_MAX_LENGTH = 1024  # bound hashing work on absurd inputs
# Arbitrary constant: serialises "is this the first user?" across app pods.
FIRST_USER_LOCK_ID = 0x41544845  # "ATHE"

_email_validator = EmailValidator()

FirstAdminHook = Callable[[User], None]
_first_admin_hooks: list[FirstAdminHook] = []


def on_first_admin(hook: FirstAdminHook) -> FirstAdminHook:
    """Run ``hook(admin)`` when the first account signs up (once per hook)."""
    if hook not in _first_admin_hooks:
        _first_admin_hooks.append(hook)
    return hook


def remove_first_admin_hook(hook: FirstAdminHook) -> None:
    if hook in _first_admin_hooks:
        _first_admin_hooks.remove(hook)


def first_admin_hooks() -> tuple[FirstAdminHook, ...]:
    return tuple(_first_admin_hooks)


def run_first_admin_hooks(admin: User) -> None:
    for hook in first_admin_hooks():
        hook(admin)


def normalize_email(raw: object) -> str:
    """Trim, lowercase the domain, validate. Raises ``ValidationFailed``."""
    if not isinstance(raw, str):
        raise ValidationFailed.for_field("email", "Enter a valid email address.")
    email = raw.strip()
    if not email or len(email) > EMAIL_MAX_LENGTH or any(ord(c) < 33 for c in email):
        raise ValidationFailed.for_field("email", "Enter a valid email address.")
    local, sep, domain = email.rpartition("@")
    email = f"{local}{sep}{domain.lower()}"
    try:
        _email_validator(email)
    except DjangoValidationError:
        raise ValidationFailed.for_field("email", "Enter a valid email address.") from None
    return email


def clean_display_name(raw: object) -> str:
    return clean_text(raw, field="display_name", max_length=NAME_MAX_LENGTH, required=True)


def check_password(password: object, user: User | None = None) -> str:
    """Run Django's password validators; raise ``ValidationFailed`` with all messages."""
    if not isinstance(password, str) or not password:
        raise ValidationFailed.for_field("password", "Enter a password.")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValidationFailed.for_field("password", "Password is too long.")
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise ValidationFailed(
            "Password is too weak.", field_errors={"password": exc.messages}
        ) from None
    return password


def apply_name(user: User, display_name: str) -> None:
    user.display_name = display_name
    user.name_search_tokens = crypto.search_tokens(display_name, context=NAME_TOKENS_CONTEXT)


def apply_email(user: User, email: str) -> None:
    user.email = email
    user.email_index = email_index_for(email)


def create_user_record(
    *,
    email: object,
    password: object,
    display_name: object = None,
    role: str = Role.READER,
    **extra,
) -> User:
    """Validate and insert one user. No first-user logic, no audit."""
    email = normalize_email(email)
    name = clean_display_name(display_name if display_name is not None else email.split("@")[0])
    user = User(role=Role(role), **extra)
    apply_email(user, email)
    apply_name(user, name)
    if password is None:
        user.set_unusable_password()
    else:
        user.set_password(check_password(password, user))
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError:
        raise Conflict("An account with this email already exists.", code="email_taken") from None
    return user


@transaction.atomic
def register_user(*, email: object, password: object, display_name: object) -> User:
    """Public sign-up. Race-safe first-Admin bootstrap via an advisory lock."""
    if password is None:  # sign-up always needs a password
        raise ValidationFailed.for_field("password", "Enter a password.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [FIRST_USER_LOCK_ID])
    is_first = not User.objects.exists()
    user = create_user_record(
        email=email,
        password=password,
        display_name=display_name,
        role=Role.ADMIN if is_first else Role.READER,
    )
    record_event(
        entity_type=EntityType.USER,
        entity_public_id=user.public_id,
        action=Action.CREATED,
        actor=user,
        changes={"role": user.role, "first_user": is_first},
    )
    if is_first:
        run_first_admin_hooks(user)
    return user
