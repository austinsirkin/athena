"""Recompute blind indexes (email lookup, name search tokens) for all users.

Run after changing ATHENA_SEARCH_HMAC_KEY. Until it finishes, logins and
name searches for not-yet-rebuilt users will not match.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import NAME_TOKENS_CONTEXT, User, email_index_for
from core import crypto


def rebuild_user(user: User) -> None:
    User.objects.filter(pk=user.pk).update(
        email_index=email_index_for(user.email),
        name_search_tokens=crypto.search_tokens(user.display_name, context=NAME_TOKENS_CONTEXT),
    )


class Command(BaseCommand):
    help = "Recompute every user's blind indexes under the current HMAC key."

    def handle(self, *args, **options):
        crypto.reset_key_cache()
        count = 0
        with transaction.atomic():
            for user in User.objects.select_for_update().order_by("pk").iterator(chunk_size=500):
                rebuild_user(user)
                count += 1
        self.stdout.write(f"rebuilt blind indexes for {count} user(s)")
