"""User icons: any common image in, a clean 256x256 PNG out.

Re-encoding (rather than storing the upload) strips EXIF metadata such as
GPS location, defeats polyglot files that are both an image and a script,
and guarantees the stored icon is exactly 256x256.
"""

from __future__ import annotations

import io
import warnings

from django.db import transaction
from PIL import Image, ImageOps, UnidentifiedImageError

from audit.models import Action
from audit.services import record_event
from core.entities import EntityType
from core.exceptions import PermissionDenied, ValidationFailed
from core.registry import get_entity

from ..models import Role, User, UserAvatar
from ..permissions import require_role

AVATAR_SIZE = 256
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_SOURCE_PIXELS = 40_000_000  # refuse decompression bombs before decoding
ALLOWED_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "GIF"})


def _invalid(message: str) -> ValidationFailed:
    return ValidationFailed.for_field("avatar", message)


def open_image(data: object) -> Image.Image:
    """Open and sanity-check an upload without fully decoding it."""
    if not isinstance(data, bytes | bytearray) or not data:
        raise _invalid("Upload an image file.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise _invalid("Image must be 5 MB or smaller.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(bytes(data)))
            image.verify()  # structural check; image is unusable afterwards
            image = Image.open(io.BytesIO(bytes(data)))
    except UnidentifiedImageError, OSError, SyntaxError, ValueError:
        raise _invalid("File is not a readable image.") from None
    except Image.DecompressionBombError, Image.DecompressionBombWarning:
        raise _invalid("Image dimensions are too large.") from None
    if image.format not in ALLOWED_FORMATS:
        raise _invalid("Use a PNG, JPEG, WebP or GIF image.")
    width, height = image.size
    if width < 1 or height < 1 or width * height > MAX_SOURCE_PIXELS:
        raise _invalid("Image dimensions are too large.")
    return image


def to_square_png(image: Image.Image, size: int = AVATAR_SIZE) -> bytes:
    """Orient, centre-crop, resize and encode as PNG (no metadata)."""
    try:
        image.seek(0)  # first frame of animations
        image = ImageOps.exif_transpose(image).convert("RGBA")
        image = ImageOps.fit(image, (size, size), method=Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, format="PNG", optimize=True)
    except OSError, ValueError, SyntaxError:
        raise _invalid("File is not a readable image.") from None
    return out.getvalue()


def process_avatar(data: object) -> bytes:
    """Upload bytes -> normalised 256x256 PNG bytes. Raises ``ValidationFailed``."""
    return to_square_png(open_image(data))


def _require_self_or_admin(actor: User, target: User) -> User:
    fresh = require_role(actor, Role.READER)
    if fresh.pk != target.pk and fresh.role != Role.ADMIN:
        raise PermissionDenied("You can only change your own icon.")
    return fresh


@transaction.atomic
def set_avatar(actor: User, target_public_id: str, data: object) -> UserAvatar:
    png = process_avatar(data)  # validate before taking locks
    target = get_entity(EntityType.USER, target_public_id, for_update=True)
    fresh = _require_self_or_admin(actor, target)
    avatar = UserAvatar.objects.filter(user=target).first()
    if avatar is None:
        avatar = UserAvatar(user=target, version=0)
    avatar.image = png
    avatar.byte_size = len(png)
    avatar.version += 1
    avatar.save()
    record_event(
        entity_type=EntityType.USER,
        entity_public_id=target.public_id,
        action=Action.AVATAR_CHANGED,
        actor=fresh,
        changes={"avatar": {"version": avatar.version, "bytes": len(png)}},
    )
    return avatar


@transaction.atomic
def remove_avatar(actor: User, target_public_id: str) -> bool:
    target = get_entity(EntityType.USER, target_public_id, for_update=True)
    fresh = _require_self_or_admin(actor, target)
    deleted, _ = UserAvatar.objects.filter(user=target).delete()
    if deleted:
        record_event(
            entity_type=EntityType.USER,
            entity_public_id=target.public_id,
            action=Action.AVATAR_CHANGED,
            actor=fresh,
            changes={"avatar": {"removed": True}},
        )
    return bool(deleted)


def get_avatar(target_public_id: str) -> UserAvatar | None:
    target = get_entity(EntityType.USER, target_public_id)
    return UserAvatar.objects.filter(user=target).first()
