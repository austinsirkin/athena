"""Database-level guarantees, applied by migrations.

The service layer already refuses these changes; the triggers make the
database refuse them too, so a bug, a shell session or a future code path
that bypasses the services still cannot rewrite history.

* ``athena_forbid_public_id_change``: a record's ``public_id`` never changes.
* ``athena_forbid_modification``: audit tables are append-only (no UPDATE or
  DELETE). The single exception is re-encrypting the audit payload during
  key rotation. ``TRUNCATE`` is still allowed so test databases can be reset.
"""

from __future__ import annotations

from django.db import migrations

CREATE_FUNCTIONS = """
CREATE OR REPLACE FUNCTION athena_forbid_public_id_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.public_id IS DISTINCT FROM OLD.public_id THEN
    RAISE EXCEPTION 'public_id of % is immutable', TG_TABLE_NAME
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END;
$$;

-- Optional TG_ARGV[0]: an encrypted column that key rotation may rewrite.
-- Allowed only when the session opted in (SET LOCAL athena.reencrypt = 'on')
-- and every other column is unchanged.
CREATE OR REPLACE FUNCTION athena_forbid_modification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND TG_NARGS = 1
     AND current_setting('athena.reencrypt', true) = 'on'
     AND (to_jsonb(NEW) - TG_ARGV[0]) = (to_jsonb(OLD) - TG_ARGV[0]) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
    USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
"""

DROP_FUNCTIONS = """
DROP FUNCTION IF EXISTS athena_forbid_public_id_change();
DROP FUNCTION IF EXISTS athena_forbid_modification();
"""


def create_functions() -> migrations.RunSQL:
    return migrations.RunSQL(CREATE_FUNCTIONS, DROP_FUNCTIONS)


def immutable_public_id(table: str) -> migrations.RunSQL:
    """Trigger: refuse UPDATEs that change ``table.public_id``."""
    trigger = f"{table}_public_id_immutable"
    return migrations.RunSQL(
        f'CREATE TRIGGER "{trigger}" BEFORE UPDATE OF public_id ON "{table}" '
        f"FOR EACH ROW EXECUTE FUNCTION athena_forbid_public_id_change();",
        f'DROP TRIGGER IF EXISTS "{trigger}" ON "{table}";',
    )


def append_only(table: str, reencryptable_column: str | None = None) -> migrations.RunSQL:
    """Trigger: refuse every UPDATE and DELETE on ``table`` (except key
    rotation rewriting ``reencryptable_column``, see the function above)."""
    trigger = f"{table}_append_only"
    arg = f"'{reencryptable_column}'" if reencryptable_column else ""
    return migrations.RunSQL(
        f'CREATE TRIGGER "{trigger}" BEFORE UPDATE OR DELETE ON "{table}" '
        f"FOR EACH ROW EXECUTE FUNCTION athena_forbid_modification({arg});",
        f'DROP TRIGGER IF EXISTS "{trigger}" ON "{table}";',
    )
