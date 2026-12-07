from core.exceptions import AthenaError, Conflict, NotFound, PermissionDenied, ValidationFailed


def test_default_messages_and_codes():
    assert NotFound().code == "not_found"
    assert PermissionDenied().message == "You do not have permission to do that."
    assert Conflict("x", code="dup").code == "dup"
    assert isinstance(ValidationFailed(), AthenaError)


def test_field_errors_are_normalised_to_lists():
    exc = ValidationFailed("bad", field_errors={"a": "one", "b": ["two", "three"]})
    assert exc.field_errors == {"a": ["one"], "b": ["two", "three"]}
    assert str(exc) == "bad"


def test_for_field_helper():
    exc = ValidationFailed.for_field("email", "Nope.")
    assert exc.message == "Nope." and exc.field_errors == {"email": ["Nope."]}
