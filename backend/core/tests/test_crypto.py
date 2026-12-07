import base64

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from core import crypto


@pytest.fixture
def fresh_keys(settings):
    """Run a test with its own keys, restoring the cached ones afterwards."""

    def _use(enc_keys, hmac_key=None):
        settings.ATHENA_FIELD_ENCRYPTION_KEYS = enc_keys
        if hmac_key is not None:
            settings.ATHENA_SEARCH_HMAC_KEY = hmac_key
        crypto.reset_key_cache()

    yield _use
    crypto.reset_key_cache()


def test_round_trip_text_and_bytes():
    token = crypto.encrypt_str("Ada Lovelace ✓")
    assert "Ada" not in token
    assert crypto.decrypt_str(token) == "Ada Lovelace ✓"
    assert crypto.decrypt_bytes(crypto.encrypt_bytes(b"\x00\xff")) == b"\x00\xff"


def test_encryption_is_randomised():
    assert crypto.encrypt_str("same") != crypto.encrypt_str("same")


def test_tampered_token_fails_closed():
    token = crypto.encrypt_str("secret")
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_str(tampered)


@pytest.mark.parametrize("bad", ["", "not-a-token", None, "é"])
def test_garbage_tokens_fail_closed(bad):
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_bytes(bad)


def test_type_errors_for_wrong_input():
    with pytest.raises(TypeError):
        crypto.encrypt_str(b"bytes")
    with pytest.raises(TypeError):
        crypto.encrypt_bytes("text")


def test_rotation_old_key_still_decrypts_and_rotate_moves_to_new(fresh_keys):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    fresh_keys([old])
    token = crypto.encrypt_str("pii")
    fresh_keys([new, old])
    assert crypto.decrypt_str(token) == "pii"
    rotated = crypto.rotate_token(token)
    fresh_keys([new])
    assert crypto.decrypt_str(rotated) == "pii"
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_str(token)


def test_rotate_rejects_garbage():
    with pytest.raises(crypto.DecryptionError):
        crypto.rotate_token("garbage")


def test_comma_separated_keys_are_accepted():
    a, b = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    assert crypto.parse_encryption_keys(f" {a} , {b} ,") == [a, b]


@pytest.mark.parametrize("raw", ["", None, [], "short", ["also-bad"]])
def test_invalid_encryption_keys_are_refused(raw):
    with pytest.raises(ImproperlyConfigured):
        crypto.parse_encryption_keys(raw)


def test_invalid_key_message_does_not_echo_the_key():
    with pytest.raises(ImproperlyConfigured) as exc:
        crypto.parse_encryption_keys("super-secret-but-invalid")
    assert "super-secret" not in str(exc.value)


@pytest.mark.parametrize("raw", ["", None, "!!!", base64.urlsafe_b64encode(b"x" * 31).decode()])
def test_short_or_invalid_hmac_keys_are_refused(raw):
    with pytest.raises(ImproperlyConfigured):
        crypto.parse_hmac_key(raw)


def test_hmac_key_without_padding_is_accepted():
    key = base64.urlsafe_b64encode(b"k" * 40).decode().rstrip("=")
    assert crypto.parse_hmac_key(key) == b"k" * 40


def test_blind_index_is_deterministic_normalised_and_context_bound():
    a = crypto.blind_index("Ada@Example.org", context="user.email")
    assert a == crypto.blind_index("  ada@example.ORG ", context="user.email")
    assert a != crypto.blind_index("ada@example.org", context="other")
    assert len(a) == 64 and "ada" not in a


def test_search_tokens_and_query_tokens_agree():
    stored = set(crypto.search_tokens("Grace Hopper", context="c"))
    for query in ["gra", "hopp", "ace hop", "G", "ho", "PER"]:
        tokens = crypto.query_tokens(query, context="c")
        assert tokens and set(tokens) <= stored, query
    assert not set(crypto.query_tokens("xyz", context="c")) <= stored


def test_short_queries_only_match_word_prefixes():
    stored = set(crypto.search_tokens("Grace Hopper", context="c"))
    assert set(crypto.query_tokens("op", context="c")).isdisjoint(stored)


def test_query_tokens_empty_for_unsearchable_input():
    assert crypto.query_tokens("", context="c") == []
    assert crypto.query_tokens(" \t ", context="c") == []


def test_tokens_are_32_bit_signed_ints():
    tokens = crypto.search_tokens("some name", context="c")
    assert all(-(2**31) <= t < 2**31 for t in tokens)
    assert tokens == sorted(set(tokens))


def test_matches_is_exact_after_normalisation():
    assert crypto.matches("hop", "Grace HOPPER")
    assert not crypto.matches("hopx", "Grace Hopper")
    assert not crypto.matches("", "anything")
    assert crypto.matches("ada", None, "Ada")
