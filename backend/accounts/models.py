"""Users: email login, role-based access, encrypted PII.

PII (email, name, bio, notes, avatar, custom fields) is encrypted at the
application layer. Two blind indexes make it usable without decrypting the
whole table:

* ``email_index``: HMAC of the normalised email. Unique, so two accounts can
  never share an address (case-insensitively), and it is the login key.
* ``name_search_tokens``: hashed trigrams of the name for "search by
  fragment of name" on the Permissions page.

Roles: Reader (read-only), Creator (read, create and update cases), Admin
(everything, including deletes, user management and site configuration).
"""

from __future__ import annotations

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Q
from django.utils import timezone

from attributes.models import EncryptedAttributeValue
from core import crypto
from core.fields import EncryptedBinaryField, EncryptedTextField
from core.ids import new_user_id
from tagging.models import AbstractTagging

EMAIL_INDEX_CONTEXT = "user.email"
NAME_TOKENS_CONTEXT = "user.name"


class Role(models.TextChoices):
    READER = "reader", "Reader"
    CREATOR = "creator", "Creator"
    ADMIN = "admin", "Admin"


ROLE_RANK = {Role.READER: 0, Role.CREATOR: 1, Role.ADMIN: 2}


def email_index_for(email: str) -> str:
    return crypto.blind_index(email, context=EMAIL_INDEX_CONTEXT)


class UserManager(BaseUserManager):
    """Account creation goes through ``accounts.services.registration``;
    these hooks exist for Django's auth machinery."""

    use_in_migrations = True

    def get_by_natural_key(self, username: str) -> User:
        return self.get(email_index=email_index_for(username or ""))

    def create_user(self, email: str, password: str | None = None, **extra) -> User:
        from accounts.services.registration import create_user_record

        return create_user_record(email=email, password=password, **extra)

    def create_superuser(self, email: str, password: str | None = None, **extra) -> User:
        extra.update(role=Role.ADMIN, is_staff=True, is_superuser=True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    public_id = models.CharField(max_length=11, unique=True, editable=False, default=new_user_id)
    email = EncryptedTextField()
    email_index = models.CharField(max_length=64, unique=True, editable=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    display_name = EncryptedTextField()
    name_search_tokens = ArrayField(models.IntegerField(), default=list, editable=False)
    bio = EncryptedTextField(blank=True, default="")
    notes = EncryptedTextField(blank=True, default="")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.READER)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)  # Django admin site only
    date_joined = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    role_changed_at = models.DateTimeField(null=True, blank=True)
    role_changed_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    objects = UserManager()

    USERNAME_FIELD = "email_index"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "athena_user"
        ordering = ["-date_joined"]
        constraints = [
            models.CheckConstraint(condition=Q(role__in=Role.values), name="user_role_valid"),
            models.CheckConstraint(
                condition=Q(email_index__regex=r"^[0-9a-f]{64}$"), name="user_email_index_format"
            ),
        ]
        indexes = [
            # Permissions page: 20 most recent users; filter by role.
            models.Index(fields=["-date_joined"], name="user_recent"),
            models.Index(fields=["role", "-date_joined"], name="user_role_recent"),
            GinIndex("name_search_tokens", name="user_name_tokens"),
        ]

    def __str__(self) -> str:
        return self.public_id

    def get_username(self) -> str:
        return self.email

    def get_full_name(self) -> str:
        return self.display_name

    def get_short_name(self) -> str:
        return self.display_name

    def has_role(self, minimum: str) -> bool:
        return self.is_active and ROLE_RANK[self.role] >= ROLE_RANK[minimum]

    @property
    def is_admin(self) -> bool:
        return self.has_role(Role.ADMIN)


class UserAvatar(models.Model):
    """The user's 256x256 PNG icon, re-encoded on upload and encrypted.

    Kept out of ``athena_user`` so user lists never load image bytes.
    """

    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    image = EncryptedBinaryField()
    content_type = models.CharField(max_length=20, default="image/png", editable=False)
    width = models.PositiveSmallIntegerField(default=256, editable=False)
    height = models.PositiveSmallIntegerField(default=256, editable=False)
    byte_size = models.PositiveIntegerField()
    version = models.PositiveIntegerField(default=1)  # cache-busting ETag
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "athena_user_avatar"
        constraints = [
            models.CheckConstraint(condition=Q(width=256, height=256), name="avatar_is_256_square"),
            models.CheckConstraint(condition=Q(content_type="image/png"), name="avatar_is_png"),
        ]

    def __str__(self) -> str:
        return f"avatar of {self.user_id}"


class UserTag(AbstractTagging):
    entity = models.ForeignKey(User, on_delete=models.CASCADE, related_name="taggings")

    class Meta:
        db_table = "athena_user_tag"
        constraints = AbstractTagging.tagging_constraints("user")
        indexes = AbstractTagging.tagging_indexes("user")


class UserAttributeValue(EncryptedAttributeValue):
    entity = models.ForeignKey(User, on_delete=models.CASCADE, related_name="attribute_values")

    class Meta:
        db_table = "athena_user_attribute_value"
        constraints = EncryptedAttributeValue.value_constraints("user_attr")


class LoginLockout(models.Model):
    """Failed sign-in counter per account, shared by every app pod.

    ``key`` is the account's email blind index (an HMAC), so the table holds
    no PII and attempts on addresses with no account are counted the same
    way as real ones: a lockout reveals nothing about which emails exist.
    """

    key = models.CharField(max_length=64, unique=True)
    failures = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField()
    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "athena_login_lockout"
        constraints = [
            models.CheckConstraint(
                condition=Q(key__regex=r"^[0-9a-f]{64}$"), name="login_lockout_key_format"
            ),
        ]

    def __str__(self) -> str:
        return f"lockout {self.key[:8]}"
