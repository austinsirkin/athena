import base64

import pytest
from django.core.exceptions import ImproperlyConfigured

from athena.config import crypto

KEY_A = base64.urlsafe_b64encode(b"a" * 32).decode()
KEY_B = base64.urlsafe_b64encode(b"b" * 32).decode()
HMAC = base64.urlsafe_b64encode(b"h" * 32).decode().rstrip("=")


class TestFieldEncryptionKeys:
    def test_single_key(self):
        assert crypto.field_encryption_keys({"ATHENA_FIELD_ENCRYPTION_KEYS": KEY_A}) == [KEY_A]

    def test_multiple_keys_keep_order_for_rotation(self):
        raw = f"{KEY_B}, {KEY_A}"
        assert crypto.field_encryption_keys({"ATHENA_FIELD_ENCRYPTION_KEYS": raw}) == [
            KEY_B,
            KEY_A,
        ]

    def test_missing_raises(self):
        with pytest.raises(ImproperlyConfigured, match="is not set"):
            crypto.field_encryption_keys({})

    def test_blank_entries_only_raises(self):
        with pytest.raises(ImproperlyConfigured, match="is not set"):
            crypto.field_encryption_keys({"ATHENA_FIELD_ENCRYPTION_KEYS": " , "})

    def test_duplicate_raises(self):
        with pytest.raises(ImproperlyConfigured, match="duplicate"):
            crypto.field_encryption_keys({"ATHENA_FIELD_ENCRYPTION_KEYS": f"{KEY_A},{KEY_A}"})

    @pytest.mark.parametrize(
        "bad",
        [
            "short",
            KEY_A.rstrip("="),  # unpadded
            base64.urlsafe_b64encode(b"x" * 31).decode().ljust(43, "A") + "=",  # wrong length
            base64.b64encode(b"\xfb" * 32).decode(),  # standard alphabet (+ or /)
            "!" * 43 + "=",
        ],
    )
    def test_invalid_key_rejected_without_echoing_it(self, bad):
        with pytest.raises(ImproperlyConfigured, match="key #2 is invalid") as info:
            crypto.field_encryption_keys({"ATHENA_FIELD_ENCRYPTION_KEYS": f"{KEY_A},{bad}"})
        assert bad not in str(info.value)


class TestSearchHmacKey:
    def test_valid_unpadded(self):
        assert crypto.search_hmac_key({"ATHENA_SEARCH_HMAC_KEY": HMAC}) == HMAC

    def test_missing_raises(self):
        with pytest.raises(ImproperlyConfigured, match="is not set"):
            crypto.search_hmac_key({})

    def test_too_short_raises(self):
        short = base64.urlsafe_b64encode(b"h" * 31).decode()
        with pytest.raises(ImproperlyConfigured, match="at least 32 bytes"):
            crypto.search_hmac_key({"ATHENA_SEARCH_HMAC_KEY": short})

    def test_not_base64_raises(self):
        with pytest.raises(ImproperlyConfigured, match="URL-safe base64"):
            crypto.search_hmac_key({"ATHENA_SEARCH_HMAC_KEY": "é" * 44})


def test_loaded_settings_expose_validated_keys(settings):
    assert len(settings.ATHENA_FIELD_ENCRYPTION_KEYS) >= 1
    assert all(crypto.validate_fernet_key(k) for k in settings.ATHENA_FIELD_ENCRYPTION_KEYS)
    assert settings.ATHENA_SEARCH_HMAC_KEY
