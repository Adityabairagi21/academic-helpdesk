import io
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from itertools import product
from pathlib import Path

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.accounts import services as accounts
from apps.audit.models import AuditLog
from apps.conftest import JSON
from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.models import AppendOnlyError
from apps.helpdesk import workflow
from apps.helpdesk.attachments import DOCX, clean_name
from apps.helpdesk.models import (
    HelpdeskQuery,
    QueryAttachment,
    QueryMessage,
    QueryStatusHistory,
    ServiceFeedback,
    Status,
)
from apps.helpdesk.tasks import close_expired_queries
from apps.institution import services as institution
from apps.institution.models import Department, QueryCategory

pytestmark = pytest.mark.django_db

PDF = b"%PDF-1.4\nbody\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20 + b"IEND\xaeB`\x82"
JPG = b"\xff\xd8\xff\xe0" + b"x" * 20 + b"\xff\xd9"


def docx(*extra):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in ("[Content_Types].xml", "word/document.xml", *extra):
            archive.writestr(name, "x")
    return buffer.getvalue()


def upload(name="a.pdf", content=PDF):
    return SimpleUploadedFile(name, content)


@pytest.fixture(autouse=True)
def private_files(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _walk(root):
    return [p for p in Path(root).rglob("*") if p.is_file()]


@pytest.fixture
def category(department):
    return QueryCategory.objects.create(name="Fees", department=department)


@pytest.fixture
def make_staff(admin, department):
    def make(number=1, where=None):
        return accounts.create_staff(
            admin,
            {
                "full_name": f"Officer {number}",
                "email": f"officer{number}@example.test",
                "department": where or department,
                "employee_code": f"E-{number}",
                "designation": "Clerk",
            },
        )

    return make


@pytest.fixture
def student(make_student):
    return make_student(1)


@pytest.fixture
def officer(make_staff):
    return make_staff(1)


def submit(student, category=None, **changes):
    values = {
        "client_token": uuid.uuid4(),
        "subject": "Receipt missing",
        "description": "Please help",
        "category": category,
    } | changes
    return workflow.submit_query(student, **values)


def put(query, status, officer=None):
    """Place a query in a status directly, to test one step at a time."""
    now = timezone.now()
    HelpdeskQuery.objects.filter(pk=query.pk).update(
        status=status,
        assigned_staff=officer.staff_profile if officer else None,
        department=officer.staff_profile.department if officer else query.department,
        resolved_at=now if status in (Status.RESOLVED, Status.CLOSED) else None,
        closed_at=now if status == Status.CLOSED else None,
    )
    return HelpdeskQuery.objects.get(pk=query.pk)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


# Submission and assignment


def test_submission_is_numbered_assigned_and_recorded(student, officer, category):
    query = submit(student, category)
    assert query.query_number == f"Q{timezone.localtime().year}-{query.pk:06}"
    assert (query.status, query.assigned_staff.user) == (Status.ASSIGNED, officer)
    history = list(query.status_history.values_list("from_status", "to_status", "changed_by"))
    assert history == [("", "pending", student.pk), ("pending", "assigned", None)]
    assert query.assignment_history.get().to_staff.user == officer
    assert AuditLog.objects.filter(action="query.submitted", actor=student).exists()


def test_least_busy_active_officer_in_the_department_is_chosen(
    admin, student, category, make_staff
):
    elsewhere = Department.objects.create(code="OTH", name="Other")
    make_staff(9, elsewhere)
    first, second, third = make_staff(1), make_staff(2), make_staff(3)
    accounts.set_staff_active(admin, third.pk, False)
    chosen = [submit(student, category).assigned_staff.user for _ in range(4)]
    assert chosen == [first, second, first, second]
    HelpdeskQuery.objects.filter(assigned_staff=second.staff_profile).update(
        status="resolved", resolved_at=timezone.now()
    )
    assert submit(student, category).assigned_staff.user == second


@pytest.mark.parametrize("reason", ["no category", "no staff", "manual"])
def test_query_waits_for_admin_when_it_cannot_be_assigned(
    admin, student, category, make_staff, reason
):
    if reason != "no staff":
        make_staff()
    if reason == "manual":
        institution.update_settings(admin, {"assignment_mode": "manual"})
    query = submit(student, None if reason == "no category" else category)
    assert (query.status, query.assigned_staff) == (Status.PENDING, None)


def test_sending_the_same_form_twice_creates_one_query(student):
    token = uuid.uuid4()
    assert submit(student, client_token=token) == submit(student, client_token=token)
    assert HelpdeskQuery.objects.count() == 1


def test_a_token_never_reveals_another_students_query(student, make_student):
    query = submit(student)
    with pytest.raises(ConflictError):
        submit(make_student(2), client_token=query.client_token)


@pytest.mark.django_db(transaction=True)
def test_simultaneous_submissions_create_one_query(student, category, officer):
    token = uuid.uuid4()

    def send(_):
        try:
            return submit(student, category, client_token=token, files=[upload()]).pk
        finally:
            connection.close()

    with ThreadPoolExecutor(4) as pool:
        results = set(pool.map(send, range(4)))
    assert len(results) == HelpdeskQuery.objects.count() == 1
    assert len(_walk(default_storage.path(""))) == 1


def test_daily_limit(student, settings):
    settings.QUERY_LIMIT_PER_DAY = 1
    submit(student)
    with pytest.raises(ThrottledError):
        submit(student)


# Transitions

ALLOWED = {
    ("pending", "assigned"),
    ("pending", "closed"),
    ("assigned", "in_progress"),
    ("assigned", "pending"),
    ("in_progress", "awaiting_student"),
    ("in_progress", "resolved"),
    ("in_progress", "pending"),
    ("in_progress", "assigned"),
    ("awaiting_student", "in_progress"),
    ("awaiting_student", "resolved"),
    ("awaiting_student", "pending"),
    ("awaiting_student", "assigned"),
    ("resolved", "closed"),
    ("resolved", "reopened"),
    ("closed", "reopened"),
    ("reopened", "in_progress"),
    ("reopened", "assigned"),
    ("reopened", "pending"),
}


@pytest.mark.parametrize(("old", "new"), list(product(Status.values, Status.values)))
def test_every_status_pair(student, admin, old, new):
    query = put(submit(student), old)
    if (old, new) in ALLOWED:
        workflow._move(query, Status(new), admin)
        assert query.status == new
        assert query.status_history.last().to_status == new
        is_open = query.resolved_at is None and query.closed_at is None
        assert is_open == (new not in ("resolved", "closed"))
    else:
        with pytest.raises(ConflictError):
            workflow._move(query, Status(new), admin)
        assert query.status_history.count() == 1


# (role, action) -> {status before: status after}. Anything else must be refused.
OFFICER_STATUSES = ("assigned", "in_progress", "awaiting_student", "reopened")
OPEN = ("pending", *OFFICER_STATUSES)
EXPECTED = {
    ("student", "reply"): {
        **{status: status for status in OPEN},
        "awaiting_student": "in_progress",
    },
    ("student", "close"): {"resolved": "closed"},
    ("student", "reopen"): {"resolved": "reopened", "closed": "reopened"},
    ("student", "feedback"): {"resolved": "resolved", "closed": "closed"},
    ("staff", "reply"): {
        "assigned": "in_progress",
        "in_progress": "in_progress",
        "awaiting_student": "awaiting_student",
        "reopened": "in_progress",
    },
    ("staff", "start"): {
        "assigned": "in_progress",
        "awaiting_student": "in_progress",
        "reopened": "in_progress",
    },
    ("staff", "request-information"): {"in_progress": "awaiting_student"},
    ("staff", "resolve"): {"in_progress": "resolved", "awaiting_student": "resolved"},
    ("staff", "forward"): dict.fromkeys(OFFICER_STATUSES, "pending"),
    ("staff", "classify"): {status: status for status in OFFICER_STATUSES},
    ("admin", "assign"): dict.fromkeys(OPEN, "assigned"),
    ("admin", "forward"): dict.fromkeys(OPEN, "pending"),
    ("admin", "close"): {"pending": "closed"},
    ("admin", "classify"): {status: status for status in OPEN},
}
ACTIONS = sorted({action for _, action in EXPECTED})


@pytest.mark.parametrize("role", ["student", "staff", "admin"])
@pytest.mark.parametrize("action", ACTIONS)
def test_every_role_action_and_status(role, action, admin, student, officer, make_staff):
    """Runs through the API, so role, status and the resulting status are all covered."""
    other = make_staff(2, Department.objects.create(code="OTH", name="Other"))
    empty = Department.objects.create(code="EMP", name="Empty")
    client = client_for({"student": student, "staff": officer, "admin": admin}[role])
    body = {
        "body": "text",
        "reason": "because",
        "rating": 4,
        "priority": "high",
        "staff": other.pk,
        "department": empty.pk,
    }
    method, path = {
        "reply": ("post", "messages"),
        "classify": ("patch", "classification"),
        "feedback": ("put", "feedback"),
    }.get(action, ("post", action))
    for status in Status.values:
        query = put(submit(student), status, officer)
        data = body | {"lock_version": query.lock_version}
        response = getattr(client, method)(f"/api/v1/queries/{query.pk}/{path}", data, JSON)
        after = EXPECTED.get((role, action), {}).get(status)
        query.refresh_from_db()
        if (role, action) not in EXPECTED:
            assert response.status_code == 403
        elif after is None:
            assert response.status_code == 409, (status, response.json())
        else:
            assert response.status_code == 200, (status, response.json())
        assert query.status == (after or status)


def test_stale_page_cannot_change_a_query(student, officer, category):
    query = submit(student, category)
    version = query.lock_version
    workflow.start(officer, query.pk, lock_version=version)
    workflow.reply(student, query.pk, body="One more thing")
    with pytest.raises(ConflictError, match="changed after"):
        workflow.resolve(officer, query.pk, lock_version=version + 1, body="Done")
    assert not QueryMessage.objects.filter(kind="resolution").exists()


def test_message_is_kept_on_the_page_after_a_conflict(student, officer, category):
    query = submit(student, category)
    workflow.reply(officer, query.pk, body="Looking")
    page = client_for(officer).post(
        f"/queries/{query.pk}/resolve", {"lock_version": 1, "body": "My long typed answer"}
    )
    html = page.content.decode()
    assert page.status_code == 409
    assert "My long typed answer" in html and "changed after you opened it" in html


# Forwarding, reassignment and reopening


def test_forward_moves_the_query_and_ends_access(student, officer, category, make_staff):
    target = Department.objects.create(code="OTH", name="Other")
    receiver = make_staff(2, target)
    query = submit(student, category)
    page = client_for(officer).post(
        f"/queries/{query.pk}/forward",
        {"lock_version": query.lock_version, "department": target.pk, "reason": "Not ours"},
    )
    assert page.headers["Location"] == "/queries"
    query.refresh_from_db()
    assert (query.status, query.assigned_staff.user) == (Status.ASSIGNED, receiver)
    assert query.department == target
    assert client_for(officer).get(f"/queries/{query.pk}").status_code == 404
    assert client_for(receiver).get(f"/queries/{query.pk}").status_code == 200
    student_page = client_for(student).get(f"/queries/{query.pk}").content.decode()
    assert "Not ours" not in student_page
    history = client_for(student).get(f"/api/v1/queries/{query.pk}/history").json()
    assert set(history) == {"status"}


def test_forward_in_the_same_department_skips_the_sender(student, officer, category, department):
    query = submit(student, category)
    workflow.forward(
        officer, query.pk, lock_version=query.lock_version, department=department, reason="Leave"
    )
    query.refresh_from_db()
    assert (query.status, query.assigned_staff) == (Status.PENDING, None)


def test_reassigning_an_assigned_query_changes_only_the_officer(
    admin, student, officer, category, make_staff
):
    query = submit(student, category)
    count = query.status_history.count()
    second = make_staff(2)
    workflow.assign(admin, query.pk, lock_version=query.lock_version, staff=second)
    query.refresh_from_db()
    assert (query.status, query.assigned_staff.user) == (Status.ASSIGNED, second)
    assert query.status_history.count() == count
    assert query.assignment_history.last().action == "reassigned"
    with pytest.raises(ConflictError, match="already has"):
        workflow.assign(admin, query.pk, lock_version=query.lock_version, staff=second)


def test_reopening_goes_back_to_the_officer_or_to_someone_else(
    admin, student, officer, category, make_staff
):
    query = put(submit(student, category), "closed", officer)
    workflow.reopen(student, query.pk, lock_version=query.lock_version, reason="Still broken")
    query.refresh_from_db()
    assert (query.status, query.assigned_staff.user) == (Status.REOPENED, officer)
    assert query.messages.last().body == "Still broken"
    query = put(query, "closed", officer)
    second = make_staff(2)
    accounts.set_staff_active(admin, officer.pk, False)
    workflow.reopen(student, query.pk, lock_version=query.lock_version, reason="Again")
    query.refresh_from_db()
    assert (query.status, query.assigned_staff.user) == (Status.ASSIGNED, second)


def test_reopening_stops_after_the_limit(admin, student):
    query = put(submit(student), "closed")
    late = timezone.now() - timedelta(days=15)
    HelpdeskQuery.objects.filter(pk=query.pk).update(closed_at=late)
    with pytest.raises(ConflictError):
        workflow.reopen(student, query.pk, lock_version=1, reason="Late")
    institution.update_settings(admin, {"reopen_days": 20})
    workflow.reopen(student, query.pk, lock_version=1, reason="In time")


def test_resolved_queries_close_automatically(admin, student):
    old, recent = put(submit(student), "resolved"), put(submit(student), "resolved")
    HelpdeskQuery.objects.filter(pk=old.pk).update(
        resolved_at=timezone.now() - timedelta(days=7, minutes=1)
    )
    close_expired_queries()
    old.refresh_from_db()
    recent.refresh_from_db()
    assert (old.status, recent.status) == (Status.CLOSED, Status.RESOLVED)
    row = old.status_history.last()
    assert row.changed_by is None and "7 days" in row.remarks


# Staff and departments with open queries


def test_officer_with_open_queries_cannot_leave(admin, student, officer, category):
    other = Department.objects.create(code="OTH", name="Other")
    query = submit(student, category)
    for leave in (
        lambda: accounts.set_staff_active(admin, officer.pk, False),
        lambda: accounts.update_staff(admin, officer.pk, {"department": other}),
    ):
        with pytest.raises(ConflictError, match="open queries: 1"):
            leave()
    accounts.update_staff(admin, officer.pk, {"designation": "Senior clerk"})
    put(query, "resolved", officer)
    accounts.set_staff_active(admin, officer.pk, False)


def test_department_with_open_queries_stays_active(admin, student, category, department):
    submit(student, category)
    institution.update_record(admin, QueryCategory, category.pk, {"is_active": False})
    with pytest.raises(ConflictError, match="open queries"):
        institution.update_record(admin, Department, department.pk, {"is_active": False})


def test_deactivated_officer_cannot_receive_a_query(admin, student, officer):
    query = submit(student)
    accounts.set_staff_active(admin, officer.pk, False)
    with pytest.raises(ConflictError, match="deactivated"):
        workflow.assign(admin, query.pk, lock_version=1, staff=officer)


# Isolation


def test_queries_are_invisible_to_everyone_else(
    student, officer, category, make_student, make_staff
):
    query = submit(student, category, files=[upload()])
    file = QueryAttachment.objects.get()
    others = [client_for(make_student(2)), client_for(make_staff(2))]
    paths = [
        f"/queries/{query.pk}",
        f"/attachments/{file.pk}",
        f"/api/v1/queries/{query.pk}",
        f"/api/v1/queries/{query.pk}/messages",
        f"/api/v1/queries/{query.pk}/history",
        f"/api/v1/attachments/{file.pk}",
    ]
    for client in others:
        assert {client.get(path).status_code for path in paths} == {404}
        assert client.get("/api/v1/queries").json()["count"] == 0
        assert client.post(f"/queries/{query.pk}/reply", {"body": "x"}).status_code == 404
        posted = client.post(f"/api/v1/queries/{query.pk}/messages", {"body": "x"}, JSON)
        assert posted.status_code == 404
    assert {Client().get(path).status_code for path in paths} == {302, 401}
    assert {client_for(officer).get(path).status_code for path in paths} == {200}


def test_student_version_omits_internal_fields(student, officer, category):
    query = submit(student, category)
    data = client_for(student).get(f"/api/v1/queries/{query.pk}").json()
    assert "priority" not in data and "student" not in data
    assert data["assigned_staff"] == "Officer 1"
    page = client_for(student).get(f"/queries/{query.pk}").content.decode()
    assert "Priority" not in page and officer.email not in page
    assert "priority" in client_for(officer).get(f"/api/v1/queries/{query.pk}").json()


def test_only_students_submit(admin, officer):
    for user in (admin, officer):
        assert client_for(user).get("/queries/new").status_code == 403
        assert client_for(user).post("/api/v1/queries", {}, JSON).status_code == 403
        with pytest.raises(PermissionDenied):
            submit(user)


def test_admin_can_read_but_not_reply(admin, student):
    query = submit(student)
    client = client_for(admin)
    assert client.get(f"/api/v1/queries/{query.pk}/messages").status_code == 200
    assert (
        client.post(f"/api/v1/queries/{query.pk}/messages", {"body": "x"}, JSON).status_code == 403
    )


def test_history_and_messages_cannot_be_changed(student):
    query = submit(student)
    workflow.reply(student, query.pk, body="Hello")
    for model in (QueryMessage, QueryStatusHistory):
        with pytest.raises(AppendOnlyError):
            model.objects.all().delete()
        with pytest.raises(AppendOnlyError):
            model.objects.first().save()


# Attachments


@pytest.mark.parametrize(
    ("name", "content", "kind"),
    [
        ("a.pdf", PDF, "application/pdf"),
        ("a.PNG", PNG, "image/png"),
        ("a.jpeg", JPG, "image/jpeg"),
        ("a.docx", docx(), DOCX),
    ],
)
def test_allowed_file_is_private_and_downloads(student, name, content, kind):
    client = client_for(student)
    data = {"client_token": uuid.uuid4(), "subject": "S", "description": "D"}
    response = client.post("/api/v1/queries", data | {"files": [upload(name, content)]})
    assert response.status_code == 201
    item = QueryAttachment.objects.get()
    assert name not in item.storage_key
    got = client.get(f"/attachments/{item.pk}")
    assert b"".join(got.streaming_content) == content
    assert got["Content-Type"] == kind
    assert got["Content-Disposition"].startswith("attachment")
    assert got["X-Content-Type-Options"] == "nosniff"
    assert client.get(f"/media/{item.storage_key}").status_code == 404


@pytest.mark.parametrize(
    "files",
    [
        [upload("a.exe", b"MZ")],
        [upload("a.pdf", b"<html><script>")],
        [upload("a.png", PDF)],
        [upload("a.pdf", b"%PDF-1.4 cut short")],
        [upload("a.docx", docx("word/vbaProject.bin"))],
        [upload("a.docx", b"PK\x03\x04broken")],
        [upload("a.html", PDF)],
        [upload("noextension", PDF)],
        [upload("big.pdf", PDF + b"x" * 5 * 1024 * 1024 + b"%%EOF")],
        [upload(f"{n}.pdf") for n in range(6)],
    ],
)
def test_refused_files_store_nothing(student, files):
    data = {"client_token": uuid.uuid4(), "subject": "S", "description": "D", "files": files}
    response = client_for(student).post("/queries/new", data)
    assert response.status_code == 200 and "id_files_error" in response.content.decode()
    assert not HelpdeskQuery.objects.exists()
    assert not _walk(default_storage.path(""))


def test_rolled_back_submission_removes_its_files(student, category, monkeypatch):
    def fail(query):
        assert _walk(default_storage.path(""))
        raise RuntimeError

    monkeypatch.setattr(workflow, "_auto_assign", fail)
    with pytest.raises(RuntimeError):
        submit(student, category, files=[upload()])
    assert not HelpdeskQuery.objects.exists()
    assert not _walk(default_storage.path(""))


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\x\\fee.pdf", "fee.pdf"),
        ('a"\r\nb<c>.pdf', "abc.pdf"),
        ("x" * 300 + ".pdf", "x" * 146 + ".pdf"),
    ],
)
def test_file_names_are_cleaned(raw, clean):
    assert clean_name(raw) == clean


# Feedback, filters and pages


def test_feedback_is_saved_once_and_can_change(student, officer, category):
    query = put(submit(student, category), "resolved", officer)
    url, client = f"/api/v1/queries/{query.pk}/feedback", client_for(student)
    for rating in (0, 6, "x"):
        assert client.put(url, {"rating": rating}, JSON).status_code == 400
    assert client.put(url, {"rating": 2}, JSON).status_code == 200
    assert client.put(url, {"rating": 5, "comment": "Great"}, JSON).status_code == 200
    assert ServiceFeedback.objects.get().rating == 5
    assert "5 out of 5" in client_for(officer).get(f"/queries/{query.pk}").content.decode()


def test_query_closed_without_an_answer_takes_no_feedback(admin, student):
    query = submit(student)
    workflow.close(admin, query.pk, lock_version=1, reason="Duplicate")
    client = client_for(student)
    assert "Duplicate" in client.get(f"/queries/{query.pk}").content.decode()
    response = client.put(f"/api/v1/queries/{query.pk}/feedback", {"rating": 1}, JSON)
    assert response.status_code == 409


def test_admin_filters(admin, student, officer, category):
    assigned, waiting = submit(student, category), submit(student, subject="Library card")
    client, today = client_for(admin), timezone.localdate()

    def ids(query):
        return {q["id"] for q in client.get(f"/api/v1/queries?{query}").json()["results"]}

    both = {assigned.pk, waiting.pk}
    assert ids("status=pending") == ids("search=library") == {waiting.pk}
    assert ids(f"search={assigned.query_number.lower()}") == {assigned.pk}
    assert ids(f"staff={officer.pk}") == ids(f"category={category.pk}") == {assigned.pk}
    assert ids("status=open") == ids(f"date_from={today}&date_to={today}") == both
    assert ids(f"date_to={today - timedelta(days=1)}") == set()
    assert client.get("/api/v1/queries?date_from=bad").status_code == 400


@pytest.mark.parametrize("status", Status.values)
def test_detail_page_works_for_every_role_and_status(admin, student, officer, status):
    query = put(submit(student), status, officer)
    for user in (admin, student, officer):
        assert client_for(user).get(f"/queries/{query.pk}").status_code == 200


def test_user_text_is_escaped(student, officer, category):
    bad = "<script>x</script>"
    query = submit(student, category, subject=bad, description=bad)
    workflow.reply(student, query.pk, body=bad)
    for url in ("/queries", f"/queries/{query.pk}"):
        assert "<script>x" not in client_for(officer).get(url).content.decode()


def test_query_counts_do_not_grow(admin, student, officer, category, django_assert_max_num_queries):
    for _ in range(12):
        query = submit(student, category)
    for _ in range(10):
        workflow.reply(student, query.pk, body="x", files=[upload()])
    client = client_for(admin)
    with django_assert_max_num_queries(12):
        client.get("/queries")
    with django_assert_max_num_queries(25):
        client.get(f"/queries/{query.pk}")
