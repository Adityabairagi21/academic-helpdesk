from django.core.management.base import BaseCommand

from apps.knowledge import pipeline
from apps.knowledge.models import DocumentVersion


class Command(BaseCommand):
    help = "Recreate the vectors of every usable version. Run it in the document worker."

    def handle(self, *args, **options):
        failed = 0
        versions = DocumentVersion.objects.filter(status=DocumentVersion.Status.INDEXED)
        for version in versions.select_related("document"):
            try:
                pipeline.rebuild(version)
                self.stdout.write(f"{version}: done")
            except Exception as exc:
                failed += 1
                self.stderr.write(f"{version}: {type(exc).__name__}")
        if failed:
            raise SystemExit(1)
