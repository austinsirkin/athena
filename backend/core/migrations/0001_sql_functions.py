from django.contrib.postgres.operations import BtreeGinExtension, CITextExtension, TrigramExtension
from django.db import migrations

from core import sql


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        # Already created by the athena_db image as superuser; these are
        # no-ops there and make a fresh database self-sufficient (all three
        # are "trusted" extensions the database owner may create).
        TrigramExtension(),
        BtreeGinExtension(),
        CITextExtension(),
        sql.create_functions(),
    ]
