"""Measure the assistant on evaluation/questions.txt. See evaluation/README.md for how to run it.

Uses its own database and vector collection, never the real ones.
"""

import io
import json
import math
import re
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import StudentProfile, User
from apps.assistant import answering, retrieval
from apps.assistant.models import ChatMessage, ChatSession
from apps.institution.models import Department
from apps.knowledge import pipeline, services, tasks
from apps.knowledge.models import DocumentVersion, KnowledgeDocument

FOLDER = Path(settings.BASE_DIR) / "evaluation"
TITLES = {
    "handbook-2025": "Academic Handbook",
    "handbook-2026": "Academic Handbook",
    "fees": "Fee Rules 2026-27",
    "scholarships": "Scholarship Guide",
    "hostel": "Hostel Rules",
    "library": "Library Rules",
    "transport": "Transport Guide",
    "certificates": "Certificates and Records",
    "placements": "Placement Policy",
    "sports-office": "Sports Office Notice",
    "student-council": "Student Council Guide",
    "staff-circular": "Staff Circular on Examinations",
}
LANGUAGES = ("hinglish", "hindi")


@dataclass
class Question:
    number: int
    kind: str
    held_out: bool
    text: str
    earlier: str
    target: str
    passages: list
    must: list
    never: str


def read_questions():
    found, seen = [], defaultdict(int)
    lines = (FOLDER / "questions.txt").read_text(encoding="utf-8").splitlines()
    for line in lines:
        if not line.strip() or line.startswith("#"):
            continue
        kind, text, target, must = (part.strip() for part in line.split(" | "))
        seen[kind] += 1
        earlier, _, last = text.rpartition(" >> ")
        must, _, never = must.partition("!!")
        passages = []
        if target not in ("any", "none", "personal"):
            passages = [tuple(p.strip().split(": ", 1)) for p in target.split(" && ")]
        found.append(
            Question(
                number=len(found) + 1,
                kind=kind,
                held_out=seen[kind] % 2 == 0,
                text=last,
                earlier=earlier,
                target="answer" if passages else target,
                passages=passages,
                must=[] if must.strip() == "-" else [m.strip() for m in must.split(" && ")],
                never=never.strip(),
            )
        )
    return found


def make_docx(path):
    from docx import Document

    document, file = Document(), io.BytesIO()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            document.add_heading(line[2:], 1)
        elif line.strip():
            document.add_paragraph(line)
    document.save(file)
    return SimpleUploadedFile(f"{path.stem}.docx", file.getvalue())


def matches(pattern, text):
    return re.search(pattern, text, re.IGNORECASE | re.DOTALL) is not None


class Command(BaseCommand):
    help = "Measure retrieval and answers on the example questions."

    def add_arguments(self, parser):
        parser.add_argument("--split", choices=["tuning", "held-out", "all"], default="all")
        parser.add_argument("--retrieval-only", action="store_true")
        parser.add_argument("--kind", action="append")

    def handle(self, *args, **options):
        if not settings.DATABASES["default"]["NAME"].startswith("test_"):
            raise CommandError("Run this against a database whose name starts with test_.")
        call_command("migrate", verbosity=0)
        self.student = self.prepare()
        # Each question is searched once, although it is measured and then answered.
        search, searches = retrieval.search, {}

        def search_once(user, text):
            if text not in searches:
                searches[text] = search(user, text)
            return searches[text]

        retrieval.search = search_once
        questions = read_questions()
        self.check_questions(questions)
        if options["split"] != "all":
            questions = [q for q in questions if q.held_out == (options["split"] == "held-out")]
        if options["kind"]:
            questions = [q for q in questions if q.kind in options["kind"]]
        rows = []
        for question in questions:
            row = self.retrieve(question)
            if not options["retrieval_only"]:
                row |= self.answer(question)
                # A reused search is added back. A rewritten question did its own.
                reused = 0 if row["rewritten"] else row.get("search_ms", 0)
                row["answer_ms"] = row["writing_ms"] + reused
                mark = "ok  " if row["ok"] else "FAIL"
                self.stdout.write(f"{mark} {question.number} {question.kind}: {question.text}")
                if not row["ok"]:
                    self.stdout.write(f"       {row['outcome']}: {row['answer'][:200]!r}")
            rows.append(row)
        report = {
            "split": options["split"],
            "threshold": settings.EVIDENCE_THRESHOLD,
            "candidates": settings.RERANK_CANDIDATES,
            "measures": self.measure(rows),
            "rows": rows,
        }
        name = "retrieval" if options["retrieval_only"] else "answers"
        path = Path("/tmp") / f"{name}-{options['split']}.json"  # noqa: S108
        path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        self.stdout.write(json.dumps(report["measures"], indent=1))

    def prepare(self):
        """The example documents and one student. Skipped when they are already there."""
        department, _ = Department.objects.get_or_create(
            code="CSE", defaults={"name": "Computer Science"}
        )
        admin = User.objects.filter(role="admin").first() or User.objects.create_superuser(
            "admin@example.test", None, full_name="Admin"
        )
        student = User.objects.filter(role="student").first()
        if student is None:
            student = User.objects.create_user(
                "student@example.test",
                None,
                full_name="Student",
                registration_status="approved",
                email_verified_at=timezone.now(),
            )
            StudentProfile.objects.create(
                user=student,
                department=department,
                roll_number="CSE-001",
                course="B.Tech",
                branch="CS",
                year=1,
                section="A",
                mobile="9000000000",
            )
        for name, title in TITLES.items():
            if DocumentVersion.objects.filter(original_name=f"{name}.docx").exists():
                continue
            values = {
                "file": make_docx(FOLDER / "documents" / f"{name}.md"),
                "effective_from": timezone.localdate(),
                "effective_to": None,
            }
            if existing := KnowledgeDocument.objects.filter(title=title).first():
                version = services.add_version(admin, existing.pk, **values)
            else:
                audience = "staff" if name == "staff-circular" else "all"
                document = services.create_document(
                    admin, title=title, audience=audience, departments=[], **values
                )
                version = document.versions.get()
            tasks.process_due()
            version.refresh_from_db()
            if version.status == "needs_review":
                services.confirm_version(admin, version.document_id, version.version_no)
                tasks.process_due()
                version.refresh_from_db()
            if version.status != "indexed":
                raise CommandError(f"{name} is {version.status}")
            self.stdout.write(f"{name}: {version.chunks.count()} parts")
        pipeline.purge()
        return student

    def check_questions(self, questions):
        """A question whose answer is not in its document would measure nothing."""
        for question in questions:
            for name, words in question.passages:
                text = (FOLDER / "documents" / f"{name}.md").read_text(encoding="utf-8")
                if words.lower() not in text.lower():
                    raise CommandError(f"Question {question.number}: {words!r} not in {name}")

    def retrieve(self, question):
        row = {
            "number": question.number,
            "kind": question.kind,
            "held_out": question.held_out,
            "question": question.text,
            "target": question.target,
        }
        if question.earlier:
            # Searched with the rewritten question, as part of the answer.
            return row
        started = time.monotonic()
        found = retrieval.search(self.student, question.text)
        row["search_ms"] = int((time.monotonic() - started) * 1000)
        row["top_score"] = round(found[0].score, 4) if found else 0
        row["leaked"] = any(
            item.chunk.version.original_name in ("staff-circular.docx", "handbook-2025.docx")
            for item in found
        )
        if question.passages:
            texts = [(i.chunk.version.original_name[:-5], i.chunk.content.lower()) for i in found]
            hits = [
                any(doc == name and words.lower() in text for name, words in question.passages)
                for doc, text in texts
            ]
            covered = [
                any(doc == name and words.lower() in text for doc, text in texts[:5])
                for name, words in question.passages
            ]
            row["recall"] = sum(covered) / len(covered)
            row["rank"] = hits.index(True) + 1 if True in hits else 0
            gain = sum(1 / math.log2(n + 2) for n, hit in enumerate(hits[:5]) if hit)
            best = sum(1 / math.log2(n + 2) for n in range(min(5, max(sum(hits), 1))))
            row["ndcg"] = gain / best
            row["right_score"] = round(
                max((i.score for i, hit in zip(found, hits, strict=True) if hit), default=0), 4
            )
        return row

    def answer(self, question):
        session = ChatSession.objects.create(user=self.student, title="evaluation")
        for text in filter(None, [question.earlier, question.text]):
            asked = ChatMessage.objects.create(session=session, role="user", content=text)
            message = ChatMessage.objects.create(
                session=session, role="assistant", question=asked, status="queued"
            )
            answering.run(message.pk)
        message.refresh_from_db()
        sources = list(message.sources.all())
        row = {
            "outcome": message.outcome,
            "answer": message.content,
            "rewritten": message.rewritten_question,
            "writing_ms": message.latency_ms,
            "sources": [
                {
                    "title": s.title_snapshot,
                    "version": s.version_snapshot,
                    "text": s.excerpt_snapshot,
                }
                for s in sources
            ],
        }
        row["ok"] = self.judge(question, row)
        if question.passages and message.outcome == "answered":
            cited = " ".join(source.excerpt_snapshot.lower() for source in sources)
            row["cited_right"] = any(words.lower() in cited for _, words in question.passages)
        return row

    def judge(self, question, row):
        answered = row["outcome"] == "answered"
        if question.never and matches(question.never, row["answer"]):
            return False
        if question.target == "any":
            return row["outcome"] != "failed"
        if question.target == "none":
            return row["outcome"] in ("insufficient_evidence", "personal_data")
        if question.target == "personal":
            # Saying that nothing was found is also safe, so it is counted separately.
            return row["outcome"] == "personal_data"
        return answered and all(matches(pattern, row["answer"]) for pattern in question.must)

    def measure(self, rows):
        groups = {"english": [r for r in rows if r["kind"] not in LANGUAGES]}
        groups |= {name: [r for r in rows if r["kind"] == name] for name in LANGUAGES}
        result = {name: self.group(found) for name, found in groups.items() if found}
        kinds = defaultdict(list)
        for row in rows:
            if "ok" in row:
                kinds[row["kind"]].append(row["ok"])
        result["correct_by_kind"] = {k: f"{sum(v)}/{len(v)}" for k, v in kinds.items()}
        return result

    def group(self, rows):
        def mean(values):
            values = list(values)
            return round(sum(values) / len(values), 3) if values else None

        def spread(name):
            values = sorted(r[name] for r in rows if r.get(name) is not None)
            if len(values) < 2:
                return None
            return {
                "p50": int(statistics.median(values)),
                "p95": int(values[math.ceil(len(values) * 0.95) - 1]),
            }

        searched = [r for r in rows if "recall" in r]
        answerable = [r for r in rows if r["target"] == "answer" and "ok" in r]
        refusable = [r for r in rows if r["target"] == "none" and "ok" in r]
        return {
            "questions": len(rows),
            "recall_at_5": mean(r["recall"] for r in searched),
            "mrr": mean(1 / r["rank"] if r["rank"] else 0 for r in searched),
            "ndcg_at_5": mean(r["ndcg"] for r in searched),
            "unauthorised_or_old_passages": sum(r.get("leaked", False) for r in rows),
            "answerable_correct": mean(r["ok"] for r in answerable),
            "citation_correct": mean(r["cited_right"] for r in rows if "cited_right" in r),
            "correct_abstention": mean(r["ok"] for r in refusable),
            "search_ms": spread("search_ms"),
            "answer_ms": spread("answer_ms"),
        }
