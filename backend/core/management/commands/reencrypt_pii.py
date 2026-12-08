"""Re-encrypt every encrypted column under the current (first) key.

Key rotation: prepend a new key to ATHENA_FIELD_ENCRYPTION_KEYS, deploy, run
this command, then remove the old key. Safe to re-run; each batch commits on
its own so it can be interrupted and resumed.
"""

from __future__ import annotations

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from core import crypto
from core.fields import EncryptedBinaryField, EncryptedJSONField, EncryptedTextField

ENCRYPTED_FIELDS = (EncryptedTextField, EncryptedBinaryField, EncryptedJSONField)


def encrypted_columns() -> list[tuple[str, str, list[str]]]:
    """``(table, pk_column, [encrypted columns])`` for every model that has some."""
    found = []
    for model in apps.get_models():
        columns = [f.column for f in model._meta.concrete_fields if isinstance(f, ENCRYPTED_FIELDS)]
        if columns and not model._meta.abstract:
            found.append((model._meta.db_table, model._meta.pk.column, columns))
    return sorted(found)


def rotate_batch(table: str, pk: str, columns: list[str], after, size: int) -> tuple[int, object]:
    """Rotate one batch of rows with primary key > ``after``. Returns (count, last pk)."""
    cols = ", ".join(f'"{c}"' for c in columns)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL athena.reencrypt = 'on'")
        cursor.execute(
            f'SELECT "{pk}", {cols} FROM "{table}" WHERE "{pk}" > %s ORDER BY "{pk}" LIMIT %s',  # noqa: S608 - identifiers come from model metadata
            [after, size],
        )
        rows = cursor.fetchall()
        assignments = ", ".join(f'"{c}" = %s' for c in columns)
        for row in rows:
            tokens = [None if t is None else crypto.rotate_token(t) for t in row[1:]]
            cursor.execute(
                f'UPDATE "{table}" SET {assignments} WHERE "{pk}" = %s',  # noqa: S608
                [*tokens, row[0]],
            )
    return len(rows), (rows[-1][0] if rows else after)


class Command(BaseCommand):
    help = "Re-encrypt all PII columns with the current first encryption key."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=500)

    def handle(self, *args, batch_size: int, **options):
        crypto.reset_key_cache()
        for table, pk, columns in encrypted_columns():
            total, after = 0, 0
            while True:
                count, after = rotate_batch(table, pk, columns, after, batch_size)
                total += count
                if count < batch_size:
                    break
            self.stdout.write(f"{table}: re-encrypted {total} row(s)")
