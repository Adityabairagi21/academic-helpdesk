import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import StudentProfile, User
from apps.core import queueing
from apps.institution.models import Department

PASSWORD = "correct-horse-battery"  # noqa: S105
JSON = "application/json"


@pytest.fixture(autouse=True)
def queue_is_up(monkeypatch):
    monkeypatch.setitem(queueing._state, "down_until", 0.0)


@pytest.fixture
def queue_is_down(monkeypatch):
    def fail(*args, **kwargs):
        raise queueing.OperationalError

    monkeypatch.setattr("celery.app.task.Task.apply_async", fail)


@pytest.fixture
def department():
    return Department.objects.create(code="CSE", name="Computer Science")


@pytest.fixture
def make_student(department):
    def make(number=1, status="approved", verified=True):
        user = User.objects.create_user(
            f"s{number}@example.test",
            PASSWORD,
            full_name=f"Student {number}",
            registration_status=status,
            email_verified_at=timezone.now() if verified else None,
        )
        StudentProfile.objects.create(
            user=user,
            department=department,
            roll_number=f"CSE-{number:03}",
            course="B.Tech",
            branch="CS",
            year=1,
            section="A",
            mobile="9000000000",
        )
        return user

    return make


@pytest.fixture
def admin():
    return User.objects.create_superuser("admin@example.test", PASSWORD, full_name="Admin")


@pytest.fixture
def admin_client_(admin):
    client = Client()
    client.force_login(admin)
    return client
