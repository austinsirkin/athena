"""``manage.py seed_demo``: add a demo project with cases at every review step."""

from django.core.management.base import BaseCommand, CommandError

from cases.demo import seed_demo
from core.exceptions import AthenaError


class Command(BaseCommand):
    help = "Create a demo project with cases at every review step (once; needs an Admin)."

    def handle(self, *args, **options):
        try:
            result = seed_demo()
        except AthenaError as exc:
            raise CommandError(str(exc)) from exc
        if result.created:
            message = f'Created "{result.project.name}" with {result.cases} cases.'
        else:
            message = f'"{result.project.name}" already exists; nothing changed.'
        self.stdout.write(self.style.SUCCESS(message))
