"""Request and response shapes.

Response serializers render the dicts built in ``presenters`` (so the
OpenAPI schema and the real responses come from the same declaration: a
missing key fails loudly in tests). Request serializers only check JSON
types and sizes; the service layer does the real validation (cleaning,
permissions, uniqueness) and raises errors with field names that match
these fields.
"""

from __future__ import annotations

from rest_framework import serializers as s

from accounts.models import Role
from accounts.services.registration import EMAIL_MAX_LENGTH, NAME_MAX_LENGTH, PASSWORD_MAX_LENGTH
from attributes.models import DataType
from audit.models import Action
from core.entities import EntityType

ROLE_CHOICES = Role.values
ENTITY_CHOICES = EntityType.values


class StrictSerializer(s.Serializer):
    """Rejects unknown keys instead of silently ignoring them."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise s.ValidationError({key: ["Unknown field."] for key in unknown})
        return super().to_internal_value(data)


# --- errors ---------------------------------------------------------------------------


class ErrorSerializer(s.Serializer):
    code = s.CharField(help_text="Stable machine-readable error code.")
    message = s.CharField(help_text="Safe to show to the user.")
    field_errors = s.DictField(child=s.ListField(child=s.CharField()), required=False)


# --- shared references ----------------------------------------------------------------


class UserRefSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()


class ProjectRefSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()


class CategoryRefSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()
    exclusive = s.BooleanField()


class TagSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()
    color = s.CharField()
    description = s.CharField(allow_blank=True)
    position = s.IntegerField()
    is_active = s.BooleanField()
    requires_admin = s.BooleanField(
        help_text="Review step: only Admins move a case into it (always true in effect for "
        "a workflow's last step)."
    )
    category = CategoryRefSerializer(allow_null=True)


AttributesField = s.DictField(
    child=s.JSONField(allow_null=True),
    help_text="Custom field values by key. Numbers are exact decimal strings; "
    "dates and date-times are ISO 8601.",
)


# --- auth -----------------------------------------------------------------------------


class CsrfSerializer(s.Serializer):
    csrf_token = s.CharField()


class SignupSerializer(StrictSerializer):
    email = s.CharField(max_length=EMAIL_MAX_LENGTH, trim_whitespace=False)
    password = s.CharField(max_length=PASSWORD_MAX_LENGTH, trim_whitespace=False)
    name = s.CharField(max_length=NAME_MAX_LENGTH, trim_whitespace=False)


class LoginSerializer(StrictSerializer):
    email = s.CharField(max_length=EMAIL_MAX_LENGTH, trim_whitespace=False)
    password = s.CharField(max_length=PASSWORD_MAX_LENGTH, trim_whitespace=False)


class MePermissionsSerializer(s.Serializer):
    can_create_cases = s.BooleanField()
    can_edit_cases = s.BooleanField()
    can_delete_cases = s.BooleanField()
    is_admin = s.BooleanField()


class MeSerializer(s.Serializer):
    id = s.CharField()
    email = s.CharField()
    name = s.CharField()
    bio = s.CharField(allow_blank=True)
    role = s.ChoiceField(choices=ROLE_CHOICES)
    date_joined = s.DateTimeField()
    has_avatar = s.BooleanField()
    avatar_version = s.IntegerField(allow_null=True)
    permissions = MePermissionsSerializer()


# --- users ----------------------------------------------------------------------------


class UserSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()
    bio = s.CharField(allow_blank=True)
    role = s.ChoiceField(choices=ROLE_CHOICES)
    is_active = s.BooleanField()
    date_joined = s.DateTimeField()
    has_avatar = s.BooleanField()
    avatar_version = s.IntegerField(allow_null=True)
    tags = TagSerializer(many=True)
    email = s.CharField(allow_null=True, help_text="Only for the user themself and Admins.")
    notes = s.CharField(allow_null=True, allow_blank=True, help_text="Admins only.")
    attributes = s.DictField(
        child=s.JSONField(allow_null=True),
        allow_null=True,
        help_text="Custom fields; only for the user themself and Admins.",
    )


class UserListSerializer(s.Serializer):
    results = UserSerializer(many=True)


class UserUpdateSerializer(StrictSerializer):
    name = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    bio = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    email = s.CharField(required=False, trim_whitespace=False, help_text="Admins only.")
    notes = s.CharField(
        required=False, allow_blank=True, trim_whitespace=False, help_text="Admins only."
    )
    is_active = s.BooleanField(required=False, help_text="Admins only.")
    attributes = s.DictField(child=s.JSONField(allow_null=True), required=False)
    tags = s.ListField(child=s.CharField(), required=False, max_length=50)


class RoleSerializer(StrictSerializer):
    role = s.ChoiceField(choices=ROLE_CHOICES)


# --- cases ----------------------------------------------------------------------------


class CasePermissionsSerializer(s.Serializer):
    can_edit = s.BooleanField()
    can_delete = s.BooleanField()


class CaseSerializer(s.Serializer):
    id = s.CharField()
    title = s.CharField()
    description = s.CharField(allow_blank=True)
    project = ProjectRefSerializer(allow_null=True)
    assignee = UserRefSerializer(allow_null=True)
    created_by = UserRefSerializer()
    created_at = s.DateTimeField()
    updated_by = UserRefSerializer()
    updated_at = s.DateTimeField()
    version = s.IntegerField()
    tags = TagSerializer(many=True)
    attributes = AttributesField


class WorkflowRefSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()


class ReviewStatusSerializer(s.Serializer):
    workflow = WorkflowRefSerializer()
    step = TagSerializer(allow_null=True)
    next_step = TagSerializer(allow_null=True)
    complete = s.BooleanField(help_text="True once the case is at its workflow's last step.")
    next_needs_admin = s.BooleanField(help_text="The next step is the approval (Admins only).")
    can_advance = s.BooleanField(help_text="The viewer may move the case to the next step.")


class CaseDetailSerializer(CaseSerializer):
    permissions = CasePermissionsSerializer()
    review = ReviewStatusSerializer(
        allow_null=True, help_text="Null when the case is in no project."
    )


class CaseListSerializer(s.Serializer):
    results = CaseSerializer(many=True)


class CaseCreateSerializer(StrictSerializer):
    title = s.CharField(trim_whitespace=False)
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    project = s.CharField(required=False, allow_null=True, allow_blank=True)
    assignee = s.CharField(required=False, allow_null=True, allow_blank=True)
    tags = s.ListField(child=s.CharField(), required=False, max_length=50)
    attributes = s.DictField(child=s.JSONField(allow_null=True), required=False)


class CaseUpdateSerializer(StrictSerializer):
    expected_version = s.IntegerField(
        min_value=1,
        help_text="Required: the version you loaded; 409 if someone changed the case since.",
    )
    title = s.CharField(required=False, trim_whitespace=False)
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    project = s.CharField(required=False, allow_null=True, allow_blank=True)
    assignee = s.CharField(required=False, allow_null=True, allow_blank=True)
    tags = s.ListField(
        child=s.CharField(),
        required=False,
        max_length=50,
        help_text="The complete tag set; omit to leave tags unchanged.",
    )
    attributes = s.DictField(
        child=s.JSONField(allow_null=True),
        required=False,
        help_text="Only the keys given change; null clears a value.",
    )


class DeletionSerializer(s.Serializer):
    case_id = s.CharField()
    deleted_by = UserRefSerializer()
    deleted_at = s.DateTimeField()


class DeletionListSerializer(s.Serializer):
    results = DeletionSerializer(many=True)


# --- history --------------------------------------------------------------------------


class EventSerializer(s.Serializer):
    action = s.ChoiceField(choices=Action.values)
    actor = UserRefSerializer()
    occurred_at = s.DateTimeField()
    version = s.IntegerField(allow_null=True)
    changes = s.JSONField()


class EventListSerializer(s.Serializer):
    results = EventSerializer(many=True)


# --- projects -------------------------------------------------------------------------


class ProjectSerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()
    description = s.CharField(allow_blank=True)
    is_archived = s.BooleanField()
    workflow = WorkflowRefSerializer(
        help_text="The review workflow (tag category) whose steps are the board's columns."
    )
    created_at = s.DateTimeField()
    updated_at = s.DateTimeField()
    version = s.IntegerField()
    tags = TagSerializer(many=True)
    attributes = AttributesField
    members = UserRefSerializer(many=True, allow_null=True, help_text="Detail view only.")


class ProjectListSerializer(s.Serializer):
    results = ProjectSerializer(many=True)


class ProjectCreateSerializer(StrictSerializer):
    name = s.CharField(trim_whitespace=False)
    workflow = s.CharField(
        help_text="Id of an existing review workflow: an exclusive tag category used on cases."
    )
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    attributes = s.DictField(child=s.JSONField(allow_null=True), required=False)


class ProjectUpdateSerializer(StrictSerializer):
    expected_version = s.IntegerField(
        min_value=1,
        help_text="Required: the version you loaded; 409 if someone changed the project since.",
    )
    name = s.CharField(required=False, trim_whitespace=False)
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    is_archived = s.BooleanField(required=False)
    workflow = s.CharField(required=False)
    attributes = s.DictField(child=s.JSONField(allow_null=True), required=False)
    tags = s.ListField(child=s.CharField(), required=False, max_length=50)


class BoardColumnSerializer(s.Serializer):
    step = TagSerializer(allow_null=True, help_text="null: cases not at any step yet.")
    total = s.IntegerField(help_text="Cases in this column; ``cases`` holds the newest of them.")
    cases = CaseSerializer(many=True)


class BoardSerializer(s.Serializer):
    project = ProjectRefSerializer()
    workflow = WorkflowRefSerializer()
    columns = BoardColumnSerializer(many=True)


class CaseMoveSerializer(StrictSerializer):
    step = s.CharField(help_text="Id of a step (tag) of the project's review workflow.")
    expected_version = s.IntegerField(min_value=1, help_text="The case version you loaded.")


class ChangedSerializer(s.Serializer):
    changed = s.BooleanField()


# --- tags -----------------------------------------------------------------------------


class TagListSerializer(s.Serializer):
    results = TagSerializer(many=True)


class TagCreateSerializer(StrictSerializer):
    name = s.CharField(trim_whitespace=False)
    category = s.CharField(required=False, allow_null=True, allow_blank=True)
    color = s.CharField(required=False, allow_null=True)
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    position = s.IntegerField(
        required=False, min_value=0, help_text="Defaults to after the category's last tag."
    )
    requires_admin = s.BooleanField(
        required=False, help_text="Admins only: moving a case into this step needs an Admin."
    )


class TagUpdateSerializer(StrictSerializer):
    name = s.CharField(required=False, trim_whitespace=False)
    color = s.CharField(required=False)
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    position = s.IntegerField(required=False, min_value=0)
    is_active = s.BooleanField(required=False)
    requires_admin = s.BooleanField(required=False)


class CategorySerializer(s.Serializer):
    id = s.CharField()
    name = s.CharField()
    description = s.CharField(allow_blank=True)
    exclusive = s.BooleanField(help_text="At most one tag per record: a workflow of review steps.")
    restricted = s.BooleanField(help_text="Only Admins create and apply its tags.")
    applies_to_cases = s.BooleanField()
    applies_to_users = s.BooleanField()
    applies_to_projects = s.BooleanField()
    position = s.IntegerField()
    tags = TagSerializer(many=True, help_text="Ordered by position (the review steps' order).")


class CategoryListSerializer(s.Serializer):
    results = CategorySerializer(many=True)


class CategoryWriteSerializer(StrictSerializer):
    name = s.CharField(required=False, trim_whitespace=False)
    description = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    exclusive = s.BooleanField(required=False)
    restricted = s.BooleanField(required=False)
    applies_to_cases = s.BooleanField(required=False)
    applies_to_users = s.BooleanField(required=False)
    applies_to_projects = s.BooleanField(required=False)
    position = s.IntegerField(required=False, min_value=0)


class TagRefSerializer(StrictSerializer):
    tag = s.CharField()


# --- custom fields --------------------------------------------------------------------


class AttributeDefinitionSerializer(s.Serializer):
    id = s.CharField()
    entity_type = s.ChoiceField(choices=ENTITY_CHOICES)
    key = s.CharField()
    label = s.CharField()
    help_text = s.CharField(allow_blank=True)
    data_type = s.ChoiceField(choices=DataType.values)
    choices = s.ListField(child=s.CharField())
    is_required = s.BooleanField()
    is_active = s.BooleanField()
    position = s.IntegerField()


class AttributeDefinitionListSerializer(s.Serializer):
    results = AttributeDefinitionSerializer(many=True)


class AttributeDefinitionCreateSerializer(StrictSerializer):
    entity_type = s.ChoiceField(choices=ENTITY_CHOICES)
    key = s.CharField()
    label = s.CharField(trim_whitespace=False)
    data_type = s.ChoiceField(choices=DataType.values)
    choices = s.ListField(child=s.CharField(), required=False, allow_null=True, max_length=200)
    is_required = s.BooleanField(required=False)
    help_text = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    position = s.IntegerField(required=False, min_value=0)


class AttributeDefinitionUpdateSerializer(StrictSerializer):
    label = s.CharField(required=False, trim_whitespace=False)
    help_text = s.CharField(required=False, allow_blank=True, trim_whitespace=False)
    choices = s.ListField(child=s.CharField(), required=False, max_length=200)
    is_required = s.BooleanField(required=False)
    is_active = s.BooleanField(required=False)
    position = s.IntegerField(required=False, min_value=0)


class AttributeRemovedSerializer(s.Serializer):
    values_deleted = s.IntegerField(help_text="Records whose value for the field was deleted.")


class AttributeUsageSerializer(s.Serializer):
    records = s.IntegerField(help_text="Records holding a value for the field.")


class AvatarUploadSerializer(s.Serializer):
    image = s.FileField(help_text="PNG, JPEG, WebP or GIF up to 5 MB; stored as 256x256 PNG.")
