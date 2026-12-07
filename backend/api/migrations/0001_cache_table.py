"""Create the shared cache table used for API rate limits (CACHES["default"]).

``createcachetable`` is idempotent and skips non-database caches, so this is
safe in every environment, including tests that use an in-memory cache.
"""

from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    call_command("createcachetable", database=schema_editor.connection.alias, verbosity=0)


class Migration(migrations.Migration):
    dependencies: list = []

    operations = [migrations.RunPython(create_cache_table, migrations.RunPython.noop)]
