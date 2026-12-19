"""Fill a separate database with a large college, to measure speed. Never the real one."""

import random
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import StaffProfile, StudentProfile, User
from apps.assistant.models import ChatMessage, ChatSession
from apps.helpdesk.models import (
    HelpdeskQuery,
    QueryMessage,
    QueryStatusHistory,
    ServiceFeedback,
)
from apps.institution.models import Department, QueryCategory
from apps.notifications.models import Notification

STUDENTS, STAFF, QUERIES, CHATS = 20_000, 200, 100_000, 100_000
BATCH = 2000
DAYS = 365
STATUSES = ["closed"] * 80 + ["resolved"] * 5 + ["in_progress"] * 7 + ["assigned"] * 6
STATUSES += ["pending"] * 2
OUTCOMES = ["answered"] * 70 + ["insufficient_evidence"] * 25 + ["failed"] * 5


class Command(BaseCommand):
    help = "Create 20,000 students and 100,000 queries in a test_ database."

    def add_arguments(self, parser):
        parser.add_argument("--password", required=True, help="For every example account.")

    def handle(self, *args, password, **options):
        if not settings.DATABASES["default"]["NAME"].startswith("test_"):
            raise CommandError("Run this against a database whose name starts with test_.")
        call_command("migrate", verbosity=0)
        if User.objects.exists():
            raise CommandError("This database already has data.")
        self.rng, self.now = random.Random(7), timezone.now()  # noqa: S311
        self.password = make_password(password)
        self.people()
        self.queries()
        self.chats()
        self.stdout.write("Ready.")

    def save(self, model, rows):
        return model.objects.bulk_create(rows, batch_size=BATCH)

    def user(self, email, name, role, **extra):
        return User(email=email, full_name=name, role=role, password=self.password, **extra)

    def people(self):
        for n in range(1, 11):
            Department.objects.create(code=f"D{n}", name=f"Department {n}")
        self.departments = list(Department.objects.order_by("pk"))
        self.save(
            QueryCategory,
            [
                QueryCategory(name=f"Category {n}", department=self.departments[n % 10])
                for n in range(30)
            ],
        )
        self.categories = list(QueryCategory.objects.all())
        User.objects.create_superuser("admin@example.test", None, full_name="Admin")
        User.objects.filter(role="admin").update(password=self.password)
        self.save(
            User,
            [
                self.user(
                    f"staff{n}@example.test", f"Staff {n}", "staff", registration_status="approved"
                )
                for n in range(STAFF)
            ],
        )
        staff = list(User.objects.filter(role="staff").order_by("pk"))
        self.save(
            StaffProfile,
            [
                StaffProfile(
                    user=user,
                    department=self.departments[n % 10],
                    employee_code=f"E{n}",
                    designation="Clerk",
                )
                for n, user in enumerate(staff)
            ],
        )
        self.officers = {d.pk: [] for d in self.departments}
        for profile in StaffProfile.objects.all():
            self.officers[profile.department_id].append(profile)
        self.save(
            User,
            [
                self.user(
                    f"student{n}@example.test",
                    f"Student {n}",
                    "student",
                    registration_status="approved",
                    email_verified_at=self.now,
                )
                for n in range(STUDENTS)
            ],
        )
        self.students = list(User.objects.filter(role="student").order_by("pk"))
        self.save(
            StudentProfile,
            [
                StudentProfile(
                    user=user,
                    department=self.departments[n % 10],
                    roll_number=f"R{n:06}",
                    course="B.Tech",
                    branch="CS",
                    year=n % 4 + 1,
                    section="A",
                    mobile="9000000000",
                )
                for n, user in enumerate(self.students)
            ],
        )

    def moment(self, n, total):
        """Spread over a year, oldest first, so ids and dates agree as they do in real use."""
        return self.now - timedelta(days=DAYS) * (1 - n / total)

    def queries(self):
        rows, rng = [], self.rng
        for n in range(QUERIES):
            category, status = rng.choice(self.categories), rng.choice(STATUSES)
            sent = self.moment(n, QUERIES)
            done = sent + timedelta(hours=rng.uniform(1, 120))
            finished = status in ("closed", "resolved")
            rows.append(
                HelpdeskQuery(
                    client_token=uuid.uuid4(),
                    query_number=f"Q{n:07}",
                    student=rng.choice(self.students),
                    subject=f"Question {n} about fees and receipts",
                    description="Please help me with this matter. " * 5,
                    category=category,
                    department_id=category.department_id,
                    assigned_staff=None
                    if status == "pending"
                    else rng.choice(self.officers[category.department_id]),
                    status=status,
                    priority=rng.choice(["low", "normal", "normal", "high", "urgent"]),
                    resolved_at=done if finished else None,
                    closed_at=done if status == "closed" else None,
                )
            )
        self.save(HelpdeskQuery, rows)
        self.backdate("helpdesk_queries", QUERIES)
        saved = list(HelpdeskQuery.objects.order_by("pk").select_related("assigned_staff"))
        self.save(
            QueryMessage,
            [
                QueryMessage(query=q, sender_id=q.student_id, sender_role="student", body="More")
                for q in saved
            ],
        )
        self.save(
            QueryStatusHistory,
            [QueryStatusHistory(query=q, to_status=q.status) for q in saved],
        )
        self.save(
            ServiceFeedback,
            [
                ServiceFeedback(query=q, rating=rng.randint(1, 5))
                for q in saved
                if q.status == "closed" and rng.random() < 0.4
            ],
        )
        self.save(
            Notification,
            [
                Notification(
                    recipient_id=q.student_id,
                    event="query_reply",
                    dedupe_key=f"load-{q.pk}",
                    title="New reply",
                    link=f"/queries/{q.pk}",
                )
                for q in saved
            ],
        )

    def chats(self):
        sessions = self.save(
            ChatSession,
            [ChatSession(user=self.rng.choice(self.students), title="Fees") for _ in range(CHATS)],
        )
        sessions = list(ChatSession.objects.order_by("pk")[: len(sessions)])
        self.save(
            ChatMessage,
            [ChatMessage(session=s, role="user", content="How much is the fee?") for s in sessions],
        )
        asked = list(ChatMessage.objects.filter(role="user").order_by("pk"))
        self.save(
            ChatMessage,
            [
                ChatMessage(
                    session_id=q.session_id,
                    role="assistant",
                    question=q,
                    content="The fee is Rs 500.",
                    outcome=self.rng.choice(OUTCOMES),
                    latency_ms=self.rng.randint(3000, 25000),
                )
                for q in asked
            ],
        )
        self.backdate("chat_messages", CHATS)

    def backdate(self, table, total):
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE {table}, (SELECT MIN(id) lo, MAX(id) hi FROM {table}) t SET "  # noqa: S608
                "created_at = NOW(6) - INTERVAL 365 * 86400 * (t.hi - id) / (t.hi - t.lo) SECOND"
            )
