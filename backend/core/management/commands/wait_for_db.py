"""``manage.py wait_for_db``: block until the database answers, or fail."""

from django.core.management.base import BaseCommand, CommandError

from core.health import check_database, wait_until_healthy


class Command(BaseCommand):
    help = "Wait until the default database accepts queries."

    def add_arguments(self, parser):
        parser.add_argument("--attempts", type=int, default=30)
        parser.add_argument("--delay", type=float, default=1.0)

    def handle(self, *args, attempts: int, delay: float, **options):
        try:
            result = wait_until_healthy(check_database, attempts, delay)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        if not result.ok:
            raise CommandError(f"Database not reachable after {attempts} attempts.")
        self.stdout.write(self.style.SUCCESS("Database is available."))
