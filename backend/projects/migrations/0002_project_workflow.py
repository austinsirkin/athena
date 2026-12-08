# Every project gets a review workflow (an exclusive tag category used on
# cases). Step 1 of 3: add the column, nullable so existing rows stay valid.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("projects", "0001_initial"),
        ("tagging", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="project",
            name="workflow",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="projects",
                to="tagging.tagcategory",
            ),
        ),
    ]
