# Step 3 of 3: every project now has a workflow; make it required.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("projects", "0003_assign_workflows"),
    ]

    operations = [
        migrations.AlterField(
            model_name="project",
            name="workflow",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="projects",
                to="tagging.tagcategory",
            ),
        ),
    ]
