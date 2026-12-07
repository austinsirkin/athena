"""User endpoints: Permissions page, profiles, privacy, roles, icons."""

from __future__ import annotations

import pytest

from accounts.models import Role, User, UserAvatar
from cases.services import create_case
from conftest import image_bytes
from tagging.services import create_category, create_tag

from .conftest import API, client_for

pytestmark = pytest.mark.django_db


def url(user_or_id, suffix: str = "") -> str:
    public_id = getattr(user_or_id, "public_id", user_or_id)
    return f"{API}/users/{public_id}{suffix}"


# --- Permissions page list and search -------------------------------------------------


def test_recent_users_lists_twenty_newest(as_admin, make_user):
    users = [make_user() for _ in range(22)]
    found = [u["id"] for u in as_admin.get(f"{API}/users/recent").json()["results"]]
    assert found == [u.public_id for u in reversed(users)][:20]


def test_recent_users_filter_by_role(as_admin, make_user, admin):
    creator = make_user(Role.CREATOR)
    make_user(Role.READER)
    found = as_admin.get(f"{API}/users/recent", {"role": "creator"}).json()["results"]
    assert [u["id"] for u in found] == [creator.public_id]


def test_invalid_role_filter_is_400(as_admin):
    response = as_admin.get(f"{API}/users", {"role": "superuser"})
    assert response.status_code == 400
    assert "role" in response.json()["field_errors"]


def test_search_users_by_name_fragment(as_admin, make_user):
    target = make_user(name="Florence Nightingale")
    make_user(name="Mary Seacole")
    found = as_admin.get(f"{API}/users", {"q": "ighting"}).json()["results"]
    assert [u["id"] for u in found] == [target.public_id]


def test_search_users_by_id(as_admin, make_user):
    target = make_user()
    found = as_admin.get(f"{API}/users", {"q": target.public_id.lower()}).json()["results"]
    assert [u["id"] for u in found] == [target.public_id]


def test_search_users_by_role_and_fragment(as_admin, make_user):
    make_user(Role.READER, name="Sam Reader")
    creator = make_user(Role.CREATOR, name="Sam Creator")
    found = as_admin.get(f"{API}/users", {"q": "Sam", "role": "creator"}).json()["results"]
    assert [u["id"] for u in found] == [creator.public_id]


def test_email_search_is_admin_only(as_admin, as_reader, make_user):
    target = make_user(email="hidden@example.org")
    by_admin = as_admin.get(f"{API}/users", {"q": "hidden@example.org"}).json()["results"]
    by_reader = as_reader.get(f"{API}/users", {"q": "hidden@example.org"}).json()["results"]
    assert [u["id"] for u in by_admin] == [target.public_id]
    assert by_reader == []


def test_user_list_needs_sign_in(anon):
    assert anon.get(f"{API}/users").status_code == 401


# --- privacy --------------------------------------------------------------------------


def test_reader_sees_public_profile_only(as_reader, make_user):
    other = make_user(name="Other Person")
    body = as_reader.get(url(other)).json()
    assert body["name"] == "Other Person"
    assert body["email"] is None and body["notes"] is None and body["attributes"] is None


def test_user_sees_own_email_but_not_admin_notes(reader):
    body = client_for(reader).get(url(reader)).json()
    assert body["email"] == reader.email
    assert body["notes"] is None
    assert body["attributes"] == {}


def test_admin_sees_everything(as_admin, reader):
    body = as_admin.get(url(reader)).json()
    assert body["email"] == reader.email
    assert body["notes"] == ""


def test_lists_apply_the_same_privacy(as_reader, make_user):
    make_user(email="private@example.org")
    for row in as_reader.get(f"{API}/users").json()["results"]:
        assert row["notes"] is None
        if row["email"] is not None:
            assert row["email"] != "private@example.org"


# --- editing --------------------------------------------------------------------------


def test_user_edits_own_name_and_bio(as_reader, reader):
    response = as_reader.patch(url(reader), {"name": "  Rex  R. ", "bio": "Ward nurse\nNights"})
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Rex R."
    assert body["bio"] == "Ward nurse\nNights"


def test_user_cannot_edit_own_email_or_notes(as_reader, reader):
    response = as_reader.patch(url(reader), {"email": "new@example.org"})
    assert response.status_code == 403


def test_user_cannot_edit_others(as_reader, creator):
    assert as_reader.patch(url(creator), {"bio": "hacked"}).status_code == 403


def test_admin_edits_every_field(as_admin, reader):
    response = as_admin.patch(
        url(reader),
        {"name": "Renamed", "bio": "b", "email": "renamed@example.org", "notes": "n"},
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["name"], body["email"], body["notes"]) == ("Renamed", "renamed@example.org", "n")
    assert body["id"] == reader.public_id


def test_id_cannot_be_edited(as_admin, reader):
    response = as_admin.patch(url(reader), {"id": "UAAAAAAAAAA"})
    assert response.status_code == 400
    assert "id" in response.json()["field_errors"]


def test_admin_email_change_to_taken_address_conflicts(as_admin, reader, creator):
    response = as_admin.patch(url(reader), {"email": creator.email})
    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"


def test_admin_deactivates_and_reactivates(as_admin, reader):
    assert as_admin.patch(url(reader), {"is_active": False}).json()["is_active"] is False
    assert client_for(User.objects.get(pk=reader.pk)).get(f"{API}/auth/me").status_code in (
        401,
        403,
    )
    assert as_admin.patch(url(reader), {"is_active": True}).json()["is_active"] is True


def test_admin_cannot_deactivate_self(as_admin, admin):
    response = as_admin.patch(url(admin), {"is_active": False})
    assert response.status_code == 409
    assert response.json()["code"] == "self_deactivate"


def test_admin_sets_user_tags_and_custom_fields(as_admin, admin, reader):
    from attributes.services import define_attribute

    define_attribute(admin, entity_type="user", key="badge", label="Badge", data_type="text")
    category = create_category(admin, name="Team")
    tag = create_tag(admin, name="ICU", category_public_id=category.public_id)
    response = as_admin.patch(url(reader), {"tags": [tag.public_id], "attributes": {"badge": "7"}})
    assert response.status_code == 200, response.content
    body = response.json()
    assert [t["name"] for t in body["tags"]] == ["ICU"]
    assert body["attributes"] == {"badge": "7"}


def test_non_admin_cannot_set_own_custom_fields(as_reader, reader):
    response = as_reader.patch(url(reader), {"attributes": {}})
    assert response.status_code == 403


def test_unknown_user_is_404(as_admin):
    assert as_admin.get(url("UAAAAAAAAAA")).status_code == 404
    assert as_admin.patch(url("UAAAAAAAAAA"), {"bio": "x"}).status_code == 404


# --- roles ----------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["reader", "creator", "admin"])
def test_admin_sets_any_role(as_admin, reader, role):
    response = as_admin.put(url(reader, "/role"), {"role": role})
    assert response.status_code == 200
    assert response.json()["role"] == role
    assert User.objects.get(pk=reader.pk).role == role


@pytest.mark.parametrize("client_fixture", ["as_reader", "as_creator"])
def test_non_admins_cannot_change_roles(request, client_fixture, make_user):
    target = make_user()
    response = request.getfixturevalue(client_fixture).put(url(target, "/role"), {"role": "admin"})
    assert response.status_code == 403
    assert User.objects.get(pk=target.pk).role == Role.READER


def test_self_promotion_is_refused(as_reader, reader):
    assert as_reader.put(url(reader, "/role"), {"role": "admin"}).status_code == 403


def test_demoted_admin_loses_access_on_next_request(make_user):
    first = make_user(Role.ADMIN)
    second = make_user(Role.ADMIN)
    target = make_user()
    first_client = client_for(first)
    client_for(second).put(url(first, "/role"), {"role": "reader"})
    response = first_client.put(url(target, "/role"), {"role": "admin"})
    assert response.status_code == 403
    assert User.objects.get(pk=target.pk).role == Role.READER


def test_last_admin_cannot_be_demoted(as_admin, admin):
    response = as_admin.put(url(admin, "/role"), {"role": "reader"})
    assert response.status_code == 409
    assert response.json()["code"] == "last_admin"


@pytest.mark.parametrize("payload", [{}, {"role": "owner"}, {"role": None}, {"role": ["admin"]}])
def test_invalid_role_payload(as_admin, reader, payload):
    response = as_admin.put(url(reader, "/role"), payload)
    assert response.status_code == 400
    assert "role" in response.json()["field_errors"]


def test_role_change_is_audited_and_visible_to_admins(as_admin, as_reader, reader):
    as_admin.put(url(reader, "/role"), {"role": "creator"})
    events = as_admin.get(url(reader, "/history")).json()["results"]
    assert events[0]["action"] == "role_changed"
    assert events[0]["changes"]["role"] == {"from": "reader", "to": "creator"}
    assert as_reader.get(url(reader, "/history")).status_code == 403


# --- user cases -----------------------------------------------------------------------


def test_user_current_cases(as_reader, creator, reader):
    mine = create_case(creator, title="Assigned", assignee=reader.public_id)
    create_case(creator, title="Not assigned")
    found = as_reader.get(url(reader, "/cases")).json()["results"]
    assert [c["id"] for c in found] == [mine.public_id]


# --- icons ----------------------------------------------------------------------------


def upload(client, user, data: bytes, name="icon.png"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return client.put(
        url(user, "/avatar"),
        {"image": SimpleUploadedFile(name, data, content_type="image/png")},
        format="multipart",
    )


def test_icon_upload_get_and_etag(as_reader, reader, png_bytes):
    response = upload(as_reader, reader, png_bytes)
    assert response.status_code == 200, response.content
    assert response.json()["has_avatar"] is True
    assert response.json()["avatar_version"] == 1
    image = as_reader.get(url(reader, "/avatar"))
    assert image.status_code == 200
    assert image["Content-Type"] == "image/png"
    assert image.content.startswith(b"\x89PNG")
    assert image["ETag"] == '"1"'
    assert "sandbox" in image["Content-Security-Policy"]
    cached = as_reader.get(url(reader, "/avatar"), HTTP_IF_NONE_MATCH='"1"')
    assert cached.status_code == 304


def test_icon_is_normalised_to_256_png(as_reader, reader):
    upload(as_reader, reader, image_bytes("JPEG", size=(800, 600)), name="x.jpg")
    avatar = UserAvatar.objects.get(user=reader)
    assert (avatar.width, avatar.height) == (256, 256)


def test_icon_must_be_an_image(as_reader, reader):
    response = upload(as_reader, reader, b"<?php echo 1; ?>")
    assert response.status_code == 400
    assert "avatar" in response.json()["field_errors"]


def test_icon_upload_needs_a_file(as_reader, reader):
    response = as_reader.put(url(reader, "/avatar"), {}, format="multipart")
    assert response.status_code == 400


def test_icon_too_large(as_reader, reader):
    response = upload(as_reader, reader, b"\x89PNG" + b"0" * (5 * 1024 * 1024 + 10))
    assert response.status_code == 400
    assert "avatar" in response.json()["field_errors"]


def test_icon_json_body_is_unsupported(as_reader, reader):
    response = as_reader.put(url(reader, "/avatar"), {"image": "x"})
    assert response.status_code == 415


def test_cannot_change_someone_elses_icon(as_reader, creator, png_bytes):
    assert upload(as_reader, creator, png_bytes).status_code == 403


def test_admin_can_change_any_icon(as_admin, reader, png_bytes):
    assert upload(as_admin, reader, png_bytes).status_code == 200


def test_missing_icon_is_404(as_reader, reader):
    response = as_reader.get(url(reader, "/avatar"))
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_icon_removal(as_reader, reader, png_bytes):
    upload(as_reader, reader, png_bytes)
    assert as_reader.delete(url(reader, "/avatar")).status_code == 204
    assert as_reader.get(url(reader, "/avatar")).status_code == 404
