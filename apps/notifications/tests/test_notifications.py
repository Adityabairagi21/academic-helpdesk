import smtplib
import uuid
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone

from apps.accounts import services as accounts
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.conftest import JSON
from apps.core import queueing
from apps.helpdesk import workflow
from apps.helpdesk.models import HelpdeskQuery
from apps.helpdesk.tasks import close_expired_queries
from apps.institution.models import Department, QueryCategory
from apps.notifications import services, tasks
from apps.notifications.models import Announcement, Notification, NotificationDeliveryLog

pytestmark = pytest.mark.django_db


@pytest.fixture
def student(make_student):
    return make_student(1)


@pytest.fixture
def make_staff(admin, department):
    def make(number=1, where=None):
        values = {
            "full_name": f"Officer {number}",
            "email": f"officer{number}@example.test",
            "department": where or department,
            "employee_code": f"E-{number}",
            "designation": "Clerk",
        }
        return accounts.create_staff(admin, values)

    return make


@pytest.fixture
def query(student, make_staff, department):
    make_staff(1)
    category = QueryCategory.objects.create(name="Fees", department=department)
    created = submit(student, category)
    Notification.objects.all().delete()
    return created


def submit(student, category=None, subject="Receipt"):
    return workflow.submit_query(
        student, client_token=uuid.uuid4(), subject=subject, description="D", category=category
    )


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def told():
    """{(role, event, has email)} for every notification so far."""
    return {
        (n.recipient.role, n.event, n.email_status != "none")
        for n in Notification.objects.select_related("recipient")
    }


# Who hears about what


def test_submission_tells_student_and_officer(student, make_staff, department):
    make_staff(1)
    Notification.objects.all().delete()
    submit(student, QueryCategory.objects.create(name="Fees", department=department))
    assert told() == {
        ("student", "query_submitted", False),
        ("student", "query_officer", False),
        ("staff", "query_assigned", True),
    }


def test_admins_hear_about_a_query_nobody_can_take(admin, student):
    submit(student)
    assert ("admin", "query_waiting", False) in told()


def test_every_workflow_step_tells_the_right_person(admin, student, query, department):
    officer = query.assigned_staff.user
    other = Department.objects.create(code="OTH", name="Other")

    def step(run, actor, **values):
        Notification.objects.all().delete()
        query.refresh_from_db()
        if run is not workflow.reply:
            values["lock_version"] = query.lock_version
        run(actor, query.pk, **values)
        return told()

    assert step(workflow.reply, officer, body="x") == {("student", "query_reply", True)}
    assert step(workflow.request_information, officer, body="x") == {
        ("student", "query_information", True)
    }
    assert step(workflow.reply, student, body="x") == {("staff", "query_student_reply", False)}
    assert step(workflow.resolve, officer, body="x") == {("student", "query_resolved", True)}
    assert step(workflow.close, student) == {("staff", "query_closed", False)}
    assert step(workflow.reopen, student, reason="x") == {("staff", "query_reopened", True)}
    assert step(workflow.forward, officer, department=other, reason="secret reason") == {
        ("student", "query_forwarded", False),
        ("admin", "query_waiting", False),
    }
    assert not Notification.objects.filter(title__contains="secret").exists()
    assert step(workflow.forward, admin, department=department, reason="x") == {
        ("student", "query_forwarded", False),
        ("student", "query_officer", False),
        ("staff", "query_assigned", True),
    }


def test_closing_without_the_student_tells_the_student(admin, student, query):
    waiting = submit(student)
    Notification.objects.all().delete()
    workflow.close(admin, waiting.pk, lock_version=waiting.lock_version, reason="Duplicate")
    assert told() == {("student", "query_closed", True)}
    HelpdeskQuery.objects.filter(pk=query.pk).update(
        status="resolved", resolved_at=timezone.now() - timedelta(days=30)
    )
    Notification.objects.all().delete()
    close_expired_queries()
    assert told() == {("student", "query_closed", True), ("staff", "query_closed", False)}


def test_a_failed_change_leaves_no_notification(student, query, monkeypatch):
    def fail(*args):
        raise RuntimeError

    monkeypatch.setattr(workflow, "_save", fail)
    with pytest.raises(RuntimeError):
        workflow.reply(student, query.pk, body="x")
    assert not Notification.objects.exists()


def test_registrations_waiting_is_told_once_a_day(admin, make_student):
    for n in range(1, 4):
        user = make_student(n, status="pending", verified=False)
        accounts.verify_email(user, "correct-horse-battery")
    item = Notification.objects.get(event="registrations_waiting")
    assert item.recipient == admin
    assert client_for(admin).get(item.link).status_code == 200


# Email delivery


@pytest.fixture
def email_item(student):
    services.notify(student, "query_reply", 1, "New\r\nreply", "/queries/1", email=True)
    return Notification.objects.get()


def due(item):
    Notification.objects.filter(pk=item.pk).update(email_next_at=timezone.now())


def test_email_is_sent_once_and_logged(email_item, mailoutbox):
    for _ in range(3):
        tasks.deliver_email(email_item.pk)
    assert len(mailoutbox) == 1
    assert mailoutbox[0].subject == "New reply"
    assert "http://" in mailoutbox[0].body and "/queries/1" in mailoutbox[0].body
    email_item.refresh_from_db()
    assert email_item.email_status == "sent"
    log = NotificationDeliveryLog.objects.get()
    assert (log.status, log.attempt, log.error) == ("sent", 1, "")


def test_same_event_is_recorded_once(student, email_item):
    services.notify(student, "query_reply", 1, "Again", "/queries/1", email=True)
    assert Notification.objects.count() == 1


def test_failed_email_is_retried_then_given_up(email_item, mailoutbox, monkeypatch):
    def refuse(*args, **kwargs):
        raise smtplib.SMTPServerDisconnected("student address here")

    with monkeypatch.context() as patch:
        patch.setattr(tasks, "send_mail", refuse)
        tasks.deliver_email(email_item.pk)
        tasks.deliver_email(email_item.pk)  # not due yet
        assert NotificationDeliveryLog.objects.count() == 1
        assert "address" not in NotificationDeliveryLog.objects.get().error
        for _ in tasks.RETRY_MINUTES:
            due(email_item)
            tasks.sweep()
    email_item.refresh_from_db()
    assert (email_item.email_status, email_item.email_attempts) == ("failed", 6)
    due(email_item)
    tasks.sweep()
    assert not mailoutbox


def test_retry_succeeds_when_the_mail_server_returns(email_item, mailoutbox, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(tasks, "send_mail", lambda *a, **k: 1 / 0)
        tasks.deliver_email(email_item.pk)
    due(email_item)
    tasks.sweep()
    assert len(mailoutbox) == 1


def test_email_missed_during_a_queue_outage_is_swept_up(
    student, mailoutbox, monkeypatch, django_capture_on_commit_callbacks
):
    def fail(*args, **kwargs):
        raise queueing.OperationalError

    with monkeypatch.context() as patch:
        patch.setattr("celery.app.task.Task.apply_async", fail)
        with django_capture_on_commit_callbacks(execute=True):
            services.notify(student, "query_reply", 1, "T", "/x", email=True)
        assert not mailoutbox
    monkeypatch.setitem(queueing._state, "down_until", 0.0)
    tasks.sweep()
    assert not mailoutbox  # too new: the direct task may still be running
    due(Notification.objects.get())
    tasks.sweep()
    assert len(mailoutbox) == 1


def test_outage_is_tried_once_then_skipped_for_a_while(student, monkeypatch):
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise queueing.OperationalError

    monkeypatch.setattr("celery.app.task.Task.apply_async", fail)
    assert [queueing.enqueue(tasks.sweep) for _ in range(3)] == [False] * 3
    assert len(calls) == 1


def test_email_stops_for_deactivated_people_and_old_decisions(
    admin, make_student, email_item, mailoutbox
):
    User.objects.filter(pk=email_item.recipient_id).update(is_active=False)
    tasks.deliver_email(email_item.pk)
    pending = make_student(5, status="pending")
    accounts.reject_student(admin, pending.pk, "Wrong")
    User.objects.filter(pk=pending.pk).update(registration_status="pending")
    tasks.deliver_email(Notification.objects.get(event="registration_decision").pk)
    assert not mailoutbox
    assert set(Notification.objects.values_list("email_status", flat=True)) == {"skipped"}


def test_tokens_are_never_stored(admin, make_staff, mailoutbox):
    make_staff(1)
    item = Notification.objects.get(event="staff_invitation")
    tasks.deliver_email(item.pk)
    assert "/password/reset/" in mailoutbox[0].body
    assert "/password/reset/" not in str(Notification.objects.values().get(pk=item.pk))
    assert client_for(item.recipient).get("/api/v1/notifications").json()["count"] == 0


# Reading


def test_people_see_and_mark_only_their_own(student, make_student, email_item):
    other = client_for(make_student(2))
    assert other.get("/api/v1/notifications").json()["count"] == 0
    assert other.post(f"/api/v1/notifications/{email_item.pk}/read").status_code == 404
    assert other.post(f"/notifications/{email_item.pk}").status_code == 404
    assert other.post("/api/v1/notifications/read-all").json() == {"marked": 0}
    mine = client_for(student)
    assert "badge-count" in mine.get("/notifications").content.decode()
    assert mine.post(f"/notifications/{email_item.pk}").headers["Location"] == "/queries/1"
    assert mine.get("/api/v1/notifications?unread=1").json()["count"] == 0
    assert mine.get("/api/v1/notifications").json()["count"] == 1
    assert "badge-count" not in mine.get("/notifications").content.decode()


def test_opening_the_query_marks_its_notifications_read(student, query):
    workflow.reply(query.assigned_staff.user, query.pk, body="x")
    services.notify(student, "other", 1, "Other", "/queries/999")
    client_for(student).get(f"/queries/{query.pk}")
    unread = Notification.objects.filter(recipient=student, read_at=None)
    assert [n.event for n in unread] == ["other"]


def test_signed_out_visitors_are_refused(client):
    assert client.get("/notifications").status_code == 302
    assert client.get("/announcements").status_code == 302
    assert client.get("/api/v1/notifications").status_code == 401
    assert client.get("/api/v1/announcements").status_code == 401


# Announcements


@pytest.fixture
def people(make_student, make_staff, department):
    other = Department.objects.create(code="OTH", name="Other")
    found = {
        "student": make_student(1),
        "other student": make_student(2),
        "staff": make_staff(1),
        "other staff": make_staff(2, other),
        "pending": make_student(3, status="pending"),
        "inactive": make_student(4),
    }
    User.objects.filter(pk=found["inactive"].pk).update(is_active=False)
    found["other student"].student_profile.department = other
    found["other student"].student_profile.save()
    return found


@pytest.mark.parametrize(
    ("audience", "own_department", "expected"),
    [
        ("all", False, {"student", "other student", "staff", "other staff"}),
        ("students", False, {"student", "other student"}),
        ("staff", False, {"staff", "other staff"}),
        ("all", True, {"student", "staff"}),
        ("students", True, {"student"}),
        ("staff", True, {"staff"}),
    ],
)
def test_announcement_reaches_exactly_its_audience(
    admin, people, department, audience, own_department, expected, monkeypatch
):
    monkeypatch.setattr(tasks, "BATCH", 2)
    item = services.publish_announcement(
        admin,
        title="Holiday",
        body="Closed on Monday",
        audience=audience,
        department=department if own_department else None,
    )
    tasks.distribute_announcement(item.pk)
    Announcement.objects.filter(pk=item.pk).update(distributed_at=None)
    tasks.distribute_announcement(item.pk)  # a retried task adds nothing
    notified = list(
        Notification.objects.filter(event="announcement").values_list("recipient", flat=True)
    )
    assert sorted(notified) == sorted(people[name].pk for name in expected)
    for name in ("student", "other student", "staff", "other staff"):
        page = client_for(people[name]).get("/announcements").content.decode()
        assert ("Closed on Monday" in page) == (name in expected)


def test_sweep_finishes_a_missed_announcement(admin, student):
    item = services.publish_announcement(admin, title="T", body="B", audience="all")
    tasks.sweep()
    assert not Notification.objects.filter(event="announcement").exists()
    Announcement.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    tasks.sweep()
    assert Notification.objects.filter(event="announcement").count() == 1
    item.refresh_from_db()
    assert item.distributed_at


def test_hidden_announcement_is_not_sent_or_shown(admin, student):
    item = services.publish_announcement(admin, title="Draft", body="B", audience="all")
    client = client_for(admin)
    url = f"/api/v1/announcements/{item.pk}"
    assert client.patch(url, {"is_active": False}, JSON).json()["is_active"] is False
    tasks.distribute_announcement(item.pk)
    assert not Notification.objects.filter(event="announcement").exists()
    assert client_for(student).get("/api/v1/announcements").json()["count"] == 0
    assert AuditLog.objects.filter(action="announcement.updated").exists()


def test_announcement_audience_is_fixed_after_publishing(admin):
    item = services.publish_announcement(admin, title="T", body="B", audience="staff")
    client, url = client_for(admin), f"/api/v1/announcements/{item.pk}"
    assert client.patch(url, {"audience": "all"}, JSON).status_code == 400
    client.post(
        f"/manage/announcements/{item.pk}", {"title": "New", "body": "B", "audience": "all"}
    )
    item.refresh_from_db()
    assert (item.title, item.audience) == ("New", "staff")


def test_only_admin_publishes(admin, student, make_staff):
    item = services.publish_announcement(admin, title="T", body="B", audience="all")
    for user in (student, make_staff(1)):
        client = client_for(user)
        assert client.get("/manage/announcements").status_code == 403
        assert client.post("/manage/announcements/new", {}).status_code == 403
        assert client.post(f"/manage/announcements/{item.pk}/active").status_code == 403
        assert client.post("/api/v1/announcements", {}, JSON).status_code == 403
        assert client.patch(f"/api/v1/announcements/{item.pk}", {}, JSON).status_code == 403
        with pytest.raises(PermissionDenied):
            services.publish_announcement(user, title="T", body="B", audience="all")


def test_announcement_pages_publish_and_escape(admin, student):
    data = {"title": "<b>T</b>", "body": "<script>x</script>", "audience": "all"}
    client = client_for(admin)
    assert client.post("/manage/announcements/new", data).status_code == 302
    for viewer, url in ((client, "/manage/announcements"), (client_for(student), "/announcements")):
        html = viewer.get(url).content.decode()
        assert "&lt;b&gt;T" in html and "<script>x" not in html
