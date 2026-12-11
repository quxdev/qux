from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from qux.auth.models import MagicLinkRequest


class Command(BaseCommand):
    help = (
        "Delete magic-link request rows older than --days (default 90). Refuses a period "
        "shorter than the link lifetime (PASSWORD_RESET_TIMEOUT), which would delete the "
        "record of links that can still be used."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--days", type=int, default=90)

    def handle(self, *args: Any, **options: Any) -> None:
        days = options["days"]
        lifetime = timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT)
        if timedelta(days=days) < lifetime:
            raise CommandError(
                f"--days {days} is shorter than the link lifetime ({lifetime}); "
                "links sent in that period could still be confirmed."
            )
        cutoff = timezone.now() - timedelta(days=days)
        deleted, _ = MagicLinkRequest.objects.filter(dtm_created__lt=cutoff).delete()
        self.stdout.write(f"Deleted {deleted} magic-link request(s) older than {days} days.")
