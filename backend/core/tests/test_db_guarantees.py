"""Invariants PostgreSQL enforces even if application code is bypassed."""

import pytest
from django.db import IntegrityError, InternalError, connection, transaction

from accounts.models import User
from audit.models import AuditEvent
from cases.models import Case, CaseDeletionLog
from cases.services import create_case, delete_case

pytestmark = pytest.mark.django_db

DB_ERRORS = (IntegrityError, InternalError)


def run_sql(sql, params=()):
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, params)


@pytest.mark.parametrize("table", ["athena_case", "athena_user"])
def test_public_ids_cannot_be_changed_even_with_raw_sql(table, creator):
    case = create_case(creator, title="Immutable")
    pk = case.pk if table == "athena_case" else creator.pk
    with pytest.raises(DB_ERRORS, match="immutable"):
        run_sql(f'UPDATE "{table}" SET public_id = %s WHERE id = %s', ["C0000000000", pk])  # noqa: S608


def test_public_id_change_through_the_orm_is_refused(creator):
    case = create_case(creator, title="Immutable")
    case.public_id = "C0000000000"
    with pytest.raises(DB_ERRORS):
        with transaction.atomic():
            case.save()


def test_other_columns_still_update_normally(creator):
    case = create_case(creator, title="Before")
    Case.objects.filter(pk=case.pk).update(title="After")
    assert Case.objects.get(pk=case.pk).title == "After"


def test_audit_events_cannot_be_updated_or_deleted(creator):
    create_case(creator, title="Audited")
    event = AuditEvent.objects.latest("id")
    with pytest.raises(DB_ERRORS, match="append-only"):
        run_sql("UPDATE athena_audit_event SET action = 'deleted' WHERE id = %s", [event.pk])
    with pytest.raises(DB_ERRORS, match="append-only"):
        run_sql("DELETE FROM athena_audit_event WHERE id = %s", [event.pk])


def test_reencrypt_mode_only_allows_rewriting_the_payload(creator):
    create_case(creator, title="Audited")
    event = AuditEvent.objects.latest("id")
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL athena.reencrypt = 'on'")
        cursor.execute("SELECT changes FROM athena_audit_event WHERE id = %s", [event.pk])
        (token,) = cursor.fetchone()
        cursor.execute(
            "UPDATE athena_audit_event SET changes = %s WHERE id = %s", [token, event.pk]
        )
    with pytest.raises(DB_ERRORS, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL athena.reencrypt = 'on'")
            cursor.execute(
                "UPDATE athena_audit_event SET action = 'deleted' WHERE id = %s", [event.pk]
            )
    with pytest.raises(DB_ERRORS, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL athena.reencrypt = 'on'")
            cursor.execute("DELETE FROM athena_audit_event WHERE id = %s", [event.pk])


def test_deletion_log_is_append_only(admin):
    case = create_case(admin, title="To delete")
    delete_case(admin, case.public_id)
    log = CaseDeletionLog.objects.get()
    with pytest.raises(DB_ERRORS, match="append-only"):
        run_sql(
            "UPDATE athena_case_deletion_log SET deleted_by_public_id = 'x' WHERE id = %s", [log.pk]
        )
    with pytest.raises(DB_ERRORS, match="append-only"):
        run_sql("DELETE FROM athena_case_deletion_log WHERE id = %s", [log.pk])


def test_users_referenced_by_history_cannot_be_hard_deleted(creator):
    create_case(creator, title="Mine")
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.filter(pk=creator.pk).delete()


def test_invalid_role_rejected_by_check_constraint(reader):
    with pytest.raises(IntegrityError):
        run_sql("UPDATE athena_user SET role = 'superuser' WHERE id = %s", [reader.pk])


def test_empty_case_title_rejected_by_check_constraint(creator):
    case = create_case(creator, title="x")
    with pytest.raises(IntegrityError):
        run_sql("UPDATE athena_case SET title = '' WHERE id = %s", [case.pk])


def explain(sql, params=()):
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        # Without these the planner may pick a full scan of an unrelated
        # index (e.g. by updated_at) once table statistics change, which
        # made this check depend on test order. Bitmap scans need a real
        # index condition, so the plan must use the index under test.
        cursor.execute("SET LOCAL enable_indexscan = off")
        cursor.execute("SET LOCAL enable_indexonlyscan = off")
        cursor.execute("EXPLAIN " + sql, params)
        return "\n".join(row[0] for row in cursor.fetchall())


@pytest.mark.parametrize(
    "queryset_factory,index",
    [
        (lambda: Case.objects.filter(title__icontains="chest"), "case_title_trgm"),
        (lambda: Case.objects.filter(description__icontains="chest"), "case_description_trgm"),
        (lambda: Case.objects.filter(title__istartswith="ch"), "case_title_prefix"),
        (lambda: Case.objects.filter(public_id__startswith="C7K"), "athena_case_public_id"),
        (lambda: User.objects.filter(name_search_tokens__contains=[1, 2]), "user_name_tokens"),
    ],
)
def test_search_queries_can_use_their_indexes(queryset_factory, index):
    sql, params = queryset_factory().query.sql_with_params()
    assert index in explain(sql, params)
