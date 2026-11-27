"""Phase 1 placeholder for the evaluator's demo-data setup command."""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Prepare demo data once warehouse models are available."

    def handle(self, *args, **options):
        self.stdout.write(
            self.style.WARNING(
                "No warehouse demo records are defined in Phase 1; nothing to seed."
            )
        )
