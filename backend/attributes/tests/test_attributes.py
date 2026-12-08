import datetime as dt
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from attributes import services
from attributes.models import AttributeDefinition
from audit.models import Action, AuditEvent
from cases.models import CaseAttributeValue
from cases.services import create_case
from core.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed

pytestmark = pytest.mark.django_db


@pytest.fixture
def priority(admin):
    return services.define_attribute(
        admin,
        entity_type="case",
        key="priority",
        label="Priority",
        data_type="choice",
        choices=["Low", "High"],
    )


@pytest.fixture
def case(creator):
    return create_case(creator, title="Case")


def test_only_admins_define_fields(creator):
    with pytest.raises(PermissionDenied):
        services.define_attribute(creator, entity_type="case", key="k", label="K", data_type="text")


@pytest.mark.parametrize(
    "overrides",
    [
        {"key": "Bad Key"},
        {"key": "1abc"},
        {"key": "a" * 51},
        {"key": "ok\n"},
        {"entity_type": "invoice"},
        {"data_type": "blob"},
        {"label": ""},
        {"data_type": "choice"},  # no options
        {"data_type": "choice", "choices": ["a", "A"]},
        {"data_type": "choice", "choices": "a,b"},
        {"choices": ["a"]},  # options on a text field
        {"is_required": "yes"},
        {"position": -1},
    ],
)
def test_definition_validation(admin, overrides):
    kwargs = {"entity_type": "case", "key": "k", "label": "K", "data_type": "text", **overrides}
    with pytest.raises(ValidationFailed):
        services.define_attribute(admin, **kwargs)


def test_duplicate_key_per_entity_type(admin, priority):
    with pytest.raises(Conflict):
        services.define_attribute(
            admin, entity_type="case", key="priority", label="P", data_type="text"
        )
    services.define_attribute(
        admin, entity_type="project", key="priority", label="P", data_type="text"
    )


def test_db_refuses_choice_field_without_options(admin):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            AttributeDefinition.objects.create(
                entity_type="case",
                key="x",
                label="X",
                data_type="choice",
                choices=[],
                created_by=admin,
            )


def test_set_values_on_case_and_read_back(admin, creator, case, priority):
    services.define_attribute(admin, entity_type="case", key="due", label="Due", data_type="date")
    services.define_attribute(
        admin, entity_type="case", key="score", label="Score", data_type="number"
    )
    changes = services.set_attributes(
        creator, "case", case.public_id, {"priority": "High", "due": "2026-02-01", "score": "7.5"}
    )
    assert set(changes) == {"priority", "due", "score"}
    assert services.read_values("case", case) == {
        "priority": "High",
        "due": dt.date(2026, 2, 1),
        "score": Decimal("7.5"),
    }
    case.refresh_from_db()
    assert case.version == 2
    event = AuditEvent.objects.get(entity_public_id=case.public_id, action=Action.ATTRIBUTE_SET)
    assert event.changes["attributes"]["priority"] == {"from": None, "to": "High"}


def test_unchanged_and_cleared_values(creator, case, priority):
    services.set_attributes(creator, "case", case.public_id, {"priority": "High"})
    assert services.set_attributes(creator, "case", case.public_id, {"priority": "High"}) == {}
    services.set_attributes(creator, "case", case.public_id, {"priority": None})
    assert services.read_values("case", case) == {}
    assert not CaseAttributeValue.objects.exists()


def test_unknown_and_inactive_fields_are_rejected(admin, creator, case, priority):
    with pytest.raises(ValidationFailed) as exc:
        services.set_attributes(creator, "case", case.public_id, {"nope": 1})
    assert exc.value.field_errors == {"nope": ["Unknown field."]}
    services.update_definition(admin, priority.public_id, {"is_active": False})
    with pytest.raises(ValidationFailed):
        services.set_attributes(creator, "case", case.public_id, {"priority": "High"})


def test_invalid_value_changes_nothing(creator, case, priority):
    with pytest.raises(ValidationFailed):
        services.set_attributes(creator, "case", case.public_id, {"priority": "Medium"})
    case.refresh_from_db()
    assert case.version == 1 and not CaseAttributeValue.objects.exists()


def test_readers_cannot_set_case_fields_and_creators_cannot_set_user_fields(
    admin, creator, reader, case, priority
):
    with pytest.raises(PermissionDenied):
        services.set_attributes(reader, "case", case.public_id, {"priority": "High"})
    services.define_attribute(
        admin, entity_type="user", key="phone", label="Phone", data_type="text"
    )
    with pytest.raises(PermissionDenied):
        services.set_attributes(creator, "user", reader.public_id, {"phone": "1"})


def test_user_fields_are_typed_through_encryption(admin, reader):
    services.define_attribute(
        admin, entity_type="user", key="start", label="Start", data_type="date"
    )
    services.set_attributes(admin, "user", reader.public_id, {"start": "2026-03-04"})
    assert services.read_values("user", reader) == {"start": dt.date(2026, 3, 4)}


def test_key_and_type_are_immutable(admin, priority):
    for field in ("key", "data_type", "entity_type", "public_id"):
        with pytest.raises(ValidationFailed):
            services.update_definition(admin, priority.public_id, {field: "x"})


def test_removing_an_option_in_use_is_a_conflict(admin, creator, case, priority):
    services.set_attributes(creator, "case", case.public_id, {"priority": "High"})
    with pytest.raises(Conflict):
        services.update_definition(admin, priority.public_id, {"choices": ["Low"]})
    updated = services.update_definition(
        admin, priority.public_id, {"choices": ["Low", "High", "Urgent"]}
    )
    assert updated.choices == ["Low", "High", "Urgent"]


def test_removing_user_choice_in_use_is_a_conflict(admin, reader):
    d = services.define_attribute(
        admin,
        entity_type="user",
        key="shift",
        label="Shift",
        data_type="choice",
        choices=["Day", "Night"],
    )
    services.set_attributes(admin, "user", reader.public_id, {"shift": "Night"})
    with pytest.raises(Conflict):
        services.update_definition(admin, d.public_id, {"choices": ["Day"]})


def test_required_fields_enforced_on_create(admin, creator):
    services.define_attribute(
        admin, entity_type="case", key="mrn_type", label="Kind", data_type="text", is_required=True
    )
    with pytest.raises(ValidationFailed) as exc:
        create_case(creator, title="Missing")
    assert exc.value.field_errors == {"mrn_type": ["This field is required."]}
    case = create_case(creator, title="Present", attributes={"mrn_type": "x"})
    with pytest.raises(ValidationFailed):
        services.set_attributes(creator, "case", case.public_id, {"mrn_type": ""})


def test_db_requires_exactly_one_value_column(creator, case, priority):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            CaseAttributeValue.objects.create(entity=case, definition=priority, updated_by=creator)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            CaseAttributeValue.objects.create(
                entity=case,
                definition=priority,
                updated_by=creator,
                value_text="a",
                value_bool=True,
            )


def test_definitions_listing_and_lookup(admin, priority):
    services.update_definition(
        admin, priority.public_id, {"label": "Prio", "position": 3, "help_text": "h"}
    )
    assert [d.label for d in services.definitions_for("case")] == ["Prio"]
    services.update_definition(admin, priority.public_id, {"is_active": False})
    assert services.definitions_for("case") == []
    assert len(services.definitions_for("case", include_inactive=True)) == 1
    with pytest.raises(NotFound):
        services.get_definition("A0000000000")
    with pytest.raises(NotFound):
        services.get_definition("garbage")


def test_values_must_be_a_mapping(creator, case):
    with pytest.raises(ValidationFailed):
        services.set_attributes(creator, "case", case.public_id, ["priority"])


# --- removing a field ----------------------------------------------------------------


def test_unused_field_is_deleted_and_its_key_reusable(admin, priority):
    assert services.field_usage(admin, priority.public_id) == 0
    assert services.remove_definition(admin, priority.public_id) == 0
    assert not AttributeDefinition.objects.filter(pk=priority.pk).exists()
    again = services.define_attribute(
        admin, entity_type="case", key="priority", label="Priority", data_type="text"
    )
    assert again.key == "priority"


def test_field_in_use_is_not_deleted_without_confirmation(admin, priority, case):
    services.set_attributes(admin, "case", case.public_id, {"priority": "High"})
    with pytest.raises(Conflict) as excinfo:
        services.remove_definition(admin, priority.public_id)
    assert excinfo.value.code == "field_in_use"
    assert (
        str(excinfo.value)
        == '1 case holds a value for "Priority". Confirm to delete the field and those values.'
    )
    assert AttributeDefinition.objects.filter(pk=priority.pk).exists()
    assert CaseAttributeValue.objects.filter(definition=priority).count() == 1


@pytest.mark.parametrize("wrong", [0, 2, 99])
def test_confirmation_must_match_the_current_count(admin, priority, case, wrong):
    services.set_attributes(admin, "case", case.public_id, {"priority": "High"})
    with pytest.raises(Conflict):
        services.remove_definition(admin, priority.public_id, confirm_records=wrong)
    assert CaseAttributeValue.objects.filter(definition=priority).exists()


@pytest.mark.parametrize("bad", [-1, True, "1", 1.0])
def test_confirmation_must_be_a_whole_number(admin, priority, bad):
    with pytest.raises(ValidationFailed):
        services.remove_definition(admin, priority.public_id, confirm_records=bad)


def test_confirmed_removal_deletes_values_and_records_them(admin, creator, priority):
    cases = [create_case(creator, title=f"C{n}") for n in range(2)]
    for c, value in zip(cases, ["Low", "High"], strict=True):
        services.set_attributes(admin, "case", c.public_id, {"priority": value})
    assert services.field_usage(admin, priority.public_id) == 2
    assert services.remove_definition(admin, priority.public_id, confirm_records=2) == 2
    assert not AttributeDefinition.objects.filter(pk=priority.pk).exists()
    assert not CaseAttributeValue.objects.exists()
    for c, value in zip(cases, ["Low", "High"], strict=True):
        event = AuditEvent.objects.filter(
            entity_public_id=c.public_id, action=Action.ATTRIBUTE_CLEARED
        ).get()
        assert event.changes["attributes"] == {"priority": {"from": value, "to": None}}
        assert event.changes["field_removed"] == "Priority"
        assert event.actor == admin


def test_retired_field_with_values_also_needs_confirmation(admin, priority, case):
    services.set_attributes(admin, "case", case.public_id, {"priority": "Low"})
    services.update_definition(admin, priority.public_id, {"is_active": False})
    with pytest.raises(Conflict):
        services.remove_definition(admin, priority.public_id)
    assert services.remove_definition(admin, priority.public_id, confirm_records=1) == 1


def test_encrypted_user_values_are_deleted_and_recorded(admin, reader):
    field = services.define_attribute(
        admin, entity_type="user", key="pager", label="Pager", data_type="text"
    )
    services.set_attributes(admin, "user", reader.public_id, {"pager": "555"})
    assert services.remove_definition(admin, field.public_id, confirm_records=1) == 1
    event = AuditEvent.objects.get(
        entity_public_id=reader.public_id, action=Action.ATTRIBUTE_CLEARED
    )
    assert event.changes["attributes"]["pager"] == {"from": "555", "to": None}


def test_a_value_added_after_counting_stops_the_removal(admin, priority, case, monkeypatch):
    """Simulates another editor filling the field in between our count and
    the delete: nothing is deleted and the Admin is asked again."""
    services.set_attributes(admin, "case", case.public_id, {"priority": "Low"})
    real_locked = services.locked_values

    def locked_then_new_value(definition):
        rows = real_locked(definition)
        other = create_case(admin, title="Other")
        CaseAttributeValue.objects.create(
            entity=other, definition=definition, value_text="High", updated_by=admin
        )
        return rows

    monkeypatch.setattr(services, "locked_values", locked_then_new_value)
    with pytest.raises(Conflict) as excinfo:
        services.remove_definition(admin, priority.public_id, confirm_records=1)
    assert excinfo.value.code == "field_in_use"
    assert AttributeDefinition.objects.filter(pk=priority.pk).exists()
    assert CaseAttributeValue.objects.filter(definition=priority, entity=case).exists()


@pytest.mark.parametrize("role_fixture", ["creator", "reader"])
def test_only_admins_remove_fields_or_see_usage(request, role_fixture, priority):
    actor = request.getfixturevalue(role_fixture)
    with pytest.raises(PermissionDenied):
        services.remove_definition(actor, priority.public_id)
    with pytest.raises(PermissionDenied):
        services.field_usage(actor, priority.public_id)
    assert AttributeDefinition.objects.filter(pk=priority.pk).exists()


@pytest.mark.parametrize("public_id", ["A0000000000", "nope", None])
def test_removing_an_unknown_field_is_not_found(admin, public_id):
    with pytest.raises(NotFound):
        services.remove_definition(admin, public_id)
