# Step 2 of 3: give every existing project a workflow.
#
# Projects get the first existing review workflow (an exclusive category used
# on cases with at least one active step, by position then name). If there is
# none, a "Review" workflow with the steps Triage -> Clinical review ->
# Approved is created; an Admin can rename or reorder them afterwards.
# Cases keep their tags, so cases already at one of the steps appear in that
# column of the board straight away.

from django.db import migrations

DEFAULT_NAME = "Review"
DEFAULT_STEPS = (("Triage", "#7FD3F5"), ("Clinical review", "#10A5E7"), ("Approved", "#1F9D6B"))


def existing_workflow(TagCategory, Tag):
    for category in TagCategory.objects.filter(is_exclusive=True, applies_to_cases=True).order_by(
        "position", "name", "pk"
    ):
        if Tag.objects.filter(category=category, is_active=True).exists():
            return category
    return None


def free_name(TagCategory):
    name, n = DEFAULT_NAME, 1
    while TagCategory.objects.filter(name__iexact=name).exists():
        n += 1
        name = f"{DEFAULT_NAME} {n}"
    return name


def create_default(TagCategory, Tag, creator):
    category = TagCategory.objects.create(
        name=free_name(TagCategory),
        description="Created when review workflows became required for projects.",
        is_exclusive=True,
        applies_to_cases=True,
        applies_to_users=False,
        applies_to_projects=False,
        created_by=creator,
    )
    for position, (name, color) in enumerate(DEFAULT_STEPS):
        Tag.objects.create(
            category=category, name=name, color=color, position=position, created_by=creator
        )
    return category


def assign(apps, schema_editor):
    Project = apps.get_model("projects", "Project")
    TagCategory = apps.get_model("tagging", "TagCategory")
    Tag = apps.get_model("tagging", "Tag")
    pending = Project.objects.filter(workflow__isnull=True).order_by("pk")
    first = pending.first()
    if first is None:
        return
    workflow = existing_workflow(TagCategory, Tag) or create_default(
        TagCategory, Tag, first.created_by
    )
    pending.update(workflow=workflow)


class Migration(migrations.Migration):
    dependencies = [
        ("projects", "0002_project_workflow"),
    ]

    operations = [
        migrations.RunPython(assign, migrations.RunPython.noop),
    ]
