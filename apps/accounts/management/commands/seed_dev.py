import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import StaffProfile, StudentProfile, User
from apps.institution.models import Department, Faq, QueryCategory

DEPARTMENTS = [
    ("CSE", "Computer Science and Engineering"),
    ("ECE", "Electronics and Communication"),
    ("MECH", "Mechanical Engineering"),
    ("ACCOUNTS", "Accounts Office"),
]


class Command(BaseCommand):
    help = "Create example departments and accounts. Development only."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This command only runs in development.")
        password = os.environ.get("DEV_SEED_PASSWORD")
        if not password:
            raise CommandError("Set DEV_SEED_PASSWORD in .env first.")
        for code, name in DEPARTMENTS:
            Department.objects.get_or_create(code=code, defaults={"name": name})
        if not User.objects.filter(email="admin@example.test").exists():
            User.objects.create_superuser("admin@example.test", password, full_name="Example Admin")
        department = Department.objects.get(code="CSE")
        for number in range(1, 13):
            email = f"student{number}@example.test"
            if User.objects.filter(email=email).exists():
                continue
            approved = number == 1
            user = User.objects.create_user(
                email,
                password,
                full_name=f"Example Student {number}",
                registration_status="approved" if approved else "pending",
            )
            StudentProfile.objects.create(
                user=user,
                department=department,
                roll_number=f"CSE-{number:03}",
                course="B.Tech",
                branch="Computer Science",
                year=1 + number % 4,
                section="A",
                mobile="9000000000",
            )
        User.objects.filter(email__endswith="@example.test", email_verified_at=None).update(
            email_verified_at=timezone.now()
        )
        if not User.objects.filter(email="staff1@example.test").exists():
            staff = User.objects.create_user(
                "staff1@example.test",
                password,
                full_name="Example Staff",
                role="staff",
                registration_status="approved",
            )
            StaffProfile.objects.create(
                user=staff, department=department, employee_code="EMP-001", designation="Lecturer"
            )
        fees, _ = QueryCategory.objects.get_or_create(
            name="Fees and payments",
            defaults={"department": Department.objects.get(code="ACCOUNTS")},
        )
        QueryCategory.objects.get_or_create(name="Course registration", department=department)
        Faq.objects.get_or_create(
            question="Where can I get a copy of my fee receipt?",
            defaults={
                "category": fees,
                "answer": "Example answer. Replace this with the institution's own wording.",
                "keywords": "payment, bill",
            },
        )
        self.stdout.write("Ready: admin@, staff1@ and student1@example.test.")
