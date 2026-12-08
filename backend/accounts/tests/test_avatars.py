import io

import pytest
from PIL import Image

from accounts.models import UserAvatar
from accounts.services import avatars
from audit.models import Action, AuditEvent
from conftest import image_bytes
from core.exceptions import PermissionDenied, ValidationFailed


def decode(png: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(png))
    image.load()
    return image


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP", "GIF"])
@pytest.mark.parametrize("size", [(300, 200), (64, 900), (256, 256), (1, 1)])
def test_any_supported_image_becomes_a_256_png(fmt, size):
    out = decode(avatars.process_avatar(image_bytes(fmt, size)))
    assert out.format == "PNG"
    assert out.size == (256, 256)


def test_metadata_is_stripped():
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"  # Make
    exif[0x8825] = {2: (51.0, 30.0, 0.0)}  # GPS
    src = image_bytes("JPEG", exif=exif.tobytes())
    assert b"SecretCamera" in src
    out = avatars.process_avatar(src)
    assert b"SecretCamera" not in out
    assert not decode(out).getexif()


def test_exif_orientation_is_applied():
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90
    buffer = io.BytesIO()
    img = Image.new("RGB", (400, 100), (255, 0, 0))
    img.paste((0, 0, 255), (0, 0, 200, 100))  # left half blue
    img.save(buffer, format="JPEG", exif=exif.tobytes())
    out = decode(avatars.process_avatar(buffer.getvalue())).convert("RGB")
    top, bottom = out.getpixel((128, 5)), out.getpixel((128, 250))
    assert top[2] > top[0] and bottom[0] > bottom[2]  # rotated: blue on top


@pytest.mark.parametrize(
    "data",
    [
        b"",
        None,
        "string",
        b"not an image at all",
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 50,  # PNG signature, garbage body
        b"GIF89a<script>alert(1)</script>",
        image_bytes("PNG")[:60],  # truncated
    ],
)
def test_non_images_are_rejected(data):
    with pytest.raises(ValidationFailed) as exc:
        avatars.process_avatar(data)
    assert "avatar" in exc.value.field_errors


def test_unsupported_formats_are_rejected():
    with pytest.raises(ValidationFailed, match="PNG, JPEG"):
        avatars.process_avatar(image_bytes("BMP"))


def test_oversized_uploads_are_rejected_before_decoding(monkeypatch):
    monkeypatch.setattr(avatars, "MAX_UPLOAD_BYTES", 100)
    with pytest.raises(ValidationFailed, match="5 MB"):
        avatars.process_avatar(image_bytes())


def test_decompression_bombs_are_rejected(monkeypatch):
    monkeypatch.setattr(avatars, "MAX_SOURCE_PIXELS", 1000)
    with pytest.raises(ValidationFailed, match="too large"):
        avatars.process_avatar(image_bytes("PNG", (100, 100)))


def test_pillow_bomb_warning_is_treated_as_error(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValidationFailed, match="too large"):
        avatars.process_avatar(image_bytes("PNG", (20, 20)))


@pytest.mark.django_db
def test_user_sets_replaces_and_removes_own_avatar(reader):
    first = avatars.set_avatar(reader, reader.public_id, image_bytes())
    second = avatars.set_avatar(reader, reader.public_id, image_bytes(color=(1, 2, 3)))
    assert (first.version, second.version) == (1, 2)
    assert UserAvatar.objects.count() == 1
    assert decode(avatars.get_avatar(reader.public_id).image).size == (256, 256)
    assert avatars.remove_avatar(reader, reader.public_id) is True
    assert avatars.remove_avatar(reader, reader.public_id) is False
    assert avatars.get_avatar(reader.public_id) is None
    assert AuditEvent.objects.filter(action=Action.AVATAR_CHANGED).count() == 3


@pytest.mark.django_db
def test_admin_can_set_anyones_avatar_but_others_cannot(admin, creator, reader):
    avatars.set_avatar(admin, reader.public_id, image_bytes())
    with pytest.raises(PermissionDenied):
        avatars.set_avatar(creator, reader.public_id, image_bytes())
    with pytest.raises(PermissionDenied):
        avatars.remove_avatar(creator, reader.public_id)


@pytest.mark.django_db
def test_invalid_upload_does_not_touch_existing_avatar(reader):
    avatars.set_avatar(reader, reader.public_id, image_bytes())
    with pytest.raises(ValidationFailed):
        avatars.set_avatar(reader, reader.public_id, b"junk")
    assert UserAvatar.objects.get().version == 1
