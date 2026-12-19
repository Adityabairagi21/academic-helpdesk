"""Measure the suggestions for queries on evaluation/queries.txt. Reads and changes no query."""

import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.ai.services import client, configuration
from services.triage.prompts import analysis_messages, analysis_schema
from services.triage.safety import in_danger

CATEGORIES = {
    "Fees": "Accounts Office",
    "Examinations": "Examination Cell",
    "Hostel": "Hostel Office",
    "Library": "Library",
    "Certificates": "Academic Office",
}


class Command(BaseCommand):
    help = "Measure category, priority and mood on the example queries."

    def handle(self, *args, **options):
        config, right, times = configuration("analysis"), {}, []
        lines = (Path(settings.BASE_DIR) / "evaluation/queries.txt").read_text(encoding="utf-8")
        rows = [line.split(" | ") for line in lines.splitlines() if line and line[0] != "#"]
        for subject, description, *expected in rows:
            started = time.monotonic()
            found = client().generate(
                analysis_messages(subject, description, CATEGORIES),
                analysis_schema(list(CATEGORIES)),
                model=config.model_name,
                temperature=config.temperature,
                context_tokens=config.context_tokens,
                timeout=config.timeout_s,
            )
            times.append(time.monotonic() - started)
            answer = found.value.model_dump()
            if in_danger(f"{subject}\n{description}"):
                answer["priority"] = "urgent"
            names = ("category", "priority", "sentiment")
            for name, accepted in zip(names, expected, strict=True):
                allowed = [accepted] if name == "category" else accepted.split()
                ok = answer[name] in allowed
                right[name] = right.get(name, 0) + ok
                if not ok:
                    self.stdout.write(f"{name}: {subject}: {answer[name]}, expected {accepted}")
        for name, count in right.items():
            self.stdout.write(f"{name}: {count} of {len(rows)}")
        self.stdout.write(f"typical time: {sorted(times)[len(times) // 2]:.1f} s")
