import re

import pytest
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts import services, tasks
from apps.accounts.models import LoginAttempt, RosterEntry, StudentProfile, User
from apps.audit.models import AuditLog
from apps.conftest import JSON, PASSWORD
from apps.core import queueing
from apps.core.models import AppendOnlyError
from apps.institution.models import Department

pytestmark = pytest.mark.django_db


def registration(chosen, /, **changes):
    return {
        "full_name": "New Person",
        "email": "New@Example.test",
        "mobile": "+91 90000 00000",
        "roll_number": "cse-100",
        "department": chosen.pk,
        "course": "B.Tech",
        "branch": "CS",
        "year": 2,
        "section": "b",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    } | changes


def sign_in(client, email, password=PASSWORD, **extra):
    return client.post("/login", {"email": email, "password": password}, **extra)


def signed_in(client):
    return client.get("/api/v1/me").status_code == 200


# Registration


def test_registration_is_pending_normalised_and_audited(client, department):
    response = client.post("/register", registration(department))
    assert response.headers["Location"] == "/register/done"
    user = User.objects.get(email="new@example.test")
    assert (user.role, user.registration_status) == ("student", "pending")
    assert (user.student_profile.roll_number, user.student_profile.section) == ("CSE-100", "B")
    assert user.student_profile.mobile == "+919000000000"
    assert AuditLog.objects.filter(action="student.registered", object_id=user.pk).exists()
    sign_in(client, user.email)
    assert not signed_in(client)


def test_registration_cannot_choose_its_own_role_or_status(client, department):
    client.post(
        "/api/v1/auth/register",
        registration(department, role="admin", registration_status="approved"),
        JSON,
    )
    user = User.objects.get()
    assert (user.role, user.registration_status) == ("student", "pending")


@pytest.mark.parametrize(
    "bad",
    [
        {"password": "short", "password_confirm": "short"},
        {"password": "password123", "password_confirm": "password123"},
        {"password_confirm": "different-password"},
        {"year": 9},
        {"department": 999999},
        {"mobile": "12"},
        {"roll_number": "<b>"},
        {"email": "nope"},
        {"email": {"a": 1}},
    ],
)
def test_bad_registration_is_refused(client, department, bad):
    response = client.post("/api/v1/auth/register", registration(department, **bad), JSON)
    assert response.status_code == 400
    assert response.json()["error"]["fields"]
    assert not User.objects.exists()


def test_inactive_department_cannot_be_chosen(client, department):
    Department.objects.update(is_active=False)
    response = client.post("/api/v1/auth/register", registration(department), JSON)
    assert "department" in response.json()["error"]["fields"]


@pytest.mark.parametrize("same", ["email", "roll_number"])
def test_duplicate_registration_conflicts(client, department, make_student, same):
    existing = make_student()
    value = existing.email if same == "email" else "cse-001"
    data = registration(department, **{same: value})
    response = client.post("/api/v1/auth/register", data, JSON)
    assert response.status_code == 409
    assert User.objects.count() == 1


def test_rejected_student_can_correct_and_register_again(client, department, make_student, admin):
    user = make_student(status="pending")
    services.reject_student(admin, user.pk, "Wrong name")
    data = registration(department, roll_number="CSE-001")
    assert client.post("/api/v1/auth/register", data, JSON).status_code == 201
    user.refresh_from_db()
    assert (user.email, user.registration_status) == ("new@example.test", "pending")
    assert user.rejection_reason == "" and user.reviewed_by is None
    assert AuditLog.objects.filter(action="student.reregistered").exists()


def test_registration_limit_per_address(client, department, settings):
    settings.REGISTER_LIMIT_IP = 1
    client.post("/register", registration(department))
    response = client.post("/register", registration(department, email="b@example.test"))
    assert response.status_code == 429


# Sign in and throttling


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_every_failed_sign_in_looks_the_same(client, make_student, status):
    make_student(1, status=status)
    inactive = make_student(2)
    User.objects.filter(pk=inactive.pk).update(is_active=False)
    make_student(3)

    def attempt(email, password):
        response = client.post("/api/v1/auth/login", {"email": email, "password": password}, JSON)
        error = response.json()["error"]
        return response.status_code, error["code"], error["message"]

    results = {
        attempt("s1@example.test", PASSWORD),
        attempt("s2@example.test", PASSWORD),
        attempt("s3@example.test", "wrong-password"),
        attempt("nobody@example.test", PASSWORD),
    }
    assert len(results) == 1
    assert results.pop()[0] == 400


def test_account_is_throttled_at_one_address_only(client, make_student, settings):
    settings.LOGIN_LIMIT_ACCOUNT_AND_IP = 3
    user = make_student()
    here = {"headers": {"X-Real-IP": "10.0.0.1"}}
    for _ in range(3):
        assert sign_in(client, user.email, "wrong", **here).status_code == 200
    assert sign_in(client, user.email, **here).status_code == 429
    assert sign_in(client, user.email, headers={"X-Real-IP": "10.0.0.2"}).status_code == 302


def test_account_is_throttled_across_addresses(client, make_student, settings):
    settings.LOGIN_LIMIT_ACCOUNT = 3
    user = make_student()
    for n in range(3):
        sign_in(client, user.email, "wrong", headers={"X-Real-IP": f"10.0.0.{n}"})
    assert sign_in(client, user.email, headers={"X-Real-IP": "10.0.0.9"}).status_code == 429


def test_address_is_throttled_across_accounts(client, settings):
    settings.LOGIN_LIMIT_IP = 3
    for n in range(3):
        sign_in(client, f"x{n}@example.test", "wrong")
    assert sign_in(client, "other@example.test", "wrong").status_code == 429


def test_unknown_account_is_throttled_like_a_real_one(client, settings):
    settings.LOGIN_LIMIT_ACCOUNT_AND_IP = 2
    codes = [sign_in(client, "ghost@example.test", "wrong").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_success_clears_the_count(client, make_student, settings):
    settings.LOGIN_LIMIT_ACCOUNT_AND_IP = 2
    user = make_student()
    for _ in range(3):
        sign_in(client, user.email, "wrong")
        assert sign_in(client, user.email).status_code == 302
        client.post("/logout")


def test_old_failures_expire(client, make_student, settings):
    settings.LOGIN_LIMIT_ACCOUNT_AND_IP = 1
    user = make_student()
    sign_in(client, user.email, "wrong")
    assert sign_in(client, user.email).status_code == 429
    settings.LOGIN_WINDOW_SECONDS = 0
    assert sign_in(client, user.email).status_code == 302


def test_attempts_do_not_store_the_email(client):
    sign_in(client, "someone@example.test", "wrong")
    attempt = LoginAttempt.objects.get()
    assert len(attempt.identifier_hash) == 64
    assert "someone" not in str(LoginAttempt.objects.values().get())


@pytest.mark.parametrize("target", ["https://evil.test/", "//evil.test", "javascript:alert(1)"])
def test_sign_in_never_redirects_to_another_site(client, make_student, target):
    user = make_student()
    data = {"email": user.email, "password": PASSWORD, "next": target}
    assert client.post("/login", data).headers["Location"] == "/"


def test_deactivation_ends_access_on_the_next_request(client, make_student, admin):
    user = make_student()
    sign_in(client, user.email)
    assert signed_in(client)
    services.set_student_active(admin, user.pk, False)
    assert not signed_in(client)


# Passwords


def reset_path(mailoutbox):
    return re.search(r"http://\S+?(/password/reset/\S+)", mailoutbox[-1].body).group(1)


def test_reset_link_works_once_and_ends_sessions(client, make_student, mailoutbox):
    user = make_student()
    other = Client()
    sign_in(other, user.email)
    client.post("/password/reset", {"email": user.email})
    path = reset_path(mailoutbox)
    form_page = client.get(path, follow=True)
    assert path.rsplit("/", 1)[1] not in form_page.redirect_chain[-1][0]
    new = {"new_password1": "another-long-phrase", "new_password2": "another-long-phrase"}
    assert client.post(form_page.redirect_chain[-1][0], new).headers["Location"] == "/login"
    assert not signed_in(other)
    assert AuditLog.objects.filter(action="password.reset").exists()
    assert "no longer works" in Client().get(path, follow=True).content.decode()
    assert sign_in(client, user.email, "another-long-phrase").status_code == 302


def test_reset_response_never_reveals_accounts(client, make_student, mailoutbox):
    make_student(1)
    make_student(2, status="pending")
    pages = set()
    for email in ("s1@example.test", "s2@example.test", "nobody@example.test"):
        pages.add(client.post("/password/reset", {"email": email}).content)
    assert len(pages) == 1
    assert [m.to for m in mailoutbox] == [["s1@example.test"]]


def test_reset_emails_are_limited(client, make_student, mailoutbox):
    user = make_student()
    for _ in range(5):
        assert client.post("/password/reset", {"email": user.email}).status_code == 200
    assert len(mailoutbox) == 3


def test_reset_link_ignores_the_host_header(client, make_student, mailoutbox, settings):
    settings.ALLOWED_HOSTS = ["*"]
    user = make_student()
    client.post("/password/reset", {"email": user.email}, headers={"host": "evil.test"})
    assert "evil.test" not in mailoutbox[0].body


def test_api_reset_rejects_bad_tokens(client, make_student):
    make_student()
    for uid in ("", "MQ", "!!", "eA"):
        data = {"uid": uid, "token": "x", "new_password1": PASSWORD, "new_password2": PASSWORD}
        response = client.post("/api/v1/auth/password/reset/confirm", data, JSON)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_token"


def test_password_change_keeps_this_session_and_ends_others(make_student):
    user = make_student()
    this, other = Client(), Client()
    sign_in(this, user.email)
    sign_in(other, user.email)
    new = {"new_password1": "another-long-phrase", "new_password2": "another-long-phrase"}
    this.post("/password/change", {"old_password": "wrong", **new})
    assert signed_in(other)
    this.post("/password/change", {"old_password": PASSWORD, **new})
    assert signed_in(this) and not signed_in(other)


def test_queue_outage_does_not_break_the_page(client, make_student, monkeypatch):
    def broken(*args, **kwargs):
        raise queueing.OperationalError

    monkeypatch.setattr("apps.accounts.tasks.send_password_reset.apply_async", broken)
    response = client.post("/password/reset", {"email": make_student().email})
    assert response.status_code == 200


# Roles and isolation

ADMIN_PAGES = ["/manage/students", "/manage/students/roster", "/manage/audit-log"]
ADMIN_API = [
    ("get", "students"),
    ("get", "students/{id}"),
    ("patch", "students/{id}"),
    ("post", "students/{id}/approve"),
    ("post", "students/{id}/reject"),
    ("post", "students/{id}/activate"),
    ("post", "students/{id}/deactivate"),
    ("post", "students/bulk"),
    ("get", "audit-logs"),
]


def login_as(role, make_student):
    client = Client()
    if role == "student":
        client.force_login(make_student(50))
    elif role == "staff":
        client.force_login(
            User.objects.create_user(
                "staff@example.test",
                PASSWORD,
                full_name="Staff",
                role="staff",
                registration_status="approved",
            )
        )
    return client


@pytest.mark.parametrize("role", ["student", "staff", None])
def test_only_admin_reaches_admin_screens_and_api(make_student, role):
    target = make_student(1, status="pending")
    client = login_as(role, make_student)
    pages = [*ADMIN_PAGES, f"/manage/students/{target.pk}"]
    assert {client.get(page).status_code for page in pages} == {403 if role else 302}
    posts = ["/manage/students/bulk", f"/manage/students/{target.pk}/approve"]
    assert {client.post(page).status_code for page in posts} == {403 if role else 302}
    codes = {
        getattr(client, method)(
            f"/api/v1/{path.format(id=target.pk)}", content_type=JSON
        ).status_code
        for method, path in ADMIN_API
    }
    assert codes == {403 if role else 401}
    target.refresh_from_db()
    assert target.registration_status == "pending"


def test_services_check_the_role_themselves(make_student):
    student = make_student()
    with pytest.raises(PermissionDenied):
        services.approve_student(student, student.pk)


def test_student_sees_only_their_own_profile_and_edits_only_mobile(client, make_student):
    make_student(2)
    client.force_login(make_student(1))
    assert client.get("/api/v1/me").json()["roll_number"] == "CSE-001"
    ok = client.patch("/api/v1/me", {"mobile": "9111111111"}, JSON)
    assert ok.json()["mobile"] == "9111111111"
    for field in ("roll_number", "email", "role", "full_name", "department"):
        assert client.patch("/api/v1/me", {field: "x"}, JSON).status_code == 400


def test_admin_student_endpoints_hide_other_accounts(admin, admin_client_):
    assert admin_client_.get(f"/api/v1/students/{admin.pk}").status_code == 404
    assert admin_client_.post(f"/api/v1/students/{admin.pk}/deactivate").status_code == 404


@pytest.mark.parametrize("path", ["/login", "/register", "/api/v1/auth/login"])
def test_public_forms_require_a_csrf_token(path):
    assert Client(enforce_csrf_checks=True).post(path, {}).status_code == 403


# Review


def test_approval_lets_the_student_in_and_sends_email(
    admin_client_, admin, make_student, mailoutbox, django_capture_on_commit_callbacks
):
    user = make_student(status="pending")
    with django_capture_on_commit_callbacks(execute=True):
        response = admin_client_.post(f"/api/v1/students/{user.pk}/approve")
    assert response.json()["registration_status"] == "approved"
    assert response.json()["reviewed_by"] == admin.email
    assert "approved" in mailoutbox[0].subject
    assert sign_in(Client(), user.email).status_code == 302
    log = AuditLog.objects.get(action="student.approved")
    assert log.actor == admin
    assert log.changes == {"registration_status": ["pending", "approved"]}
    assert log.ip == "127.0.0.1" and log.request_id == response["X-Request-ID"]
    assert admin_client_.post(f"/api/v1/students/{user.pk}/approve").status_code == 409


def test_rejection_needs_a_reason_and_emails_it(
    admin_client_, make_student, mailoutbox, django_capture_on_commit_callbacks
):
    user = make_student(status="pending")
    url = f"/api/v1/students/{user.pk}/reject"
    assert admin_client_.post(url, {}, JSON).status_code == 400
    with django_capture_on_commit_callbacks(execute=True):
        assert admin_client_.post(url, {"reason": "Not enrolled"}, JSON).status_code == 200
    assert "Not enrolled" in mailoutbox[0].body
    assert admin_client_.post(url, {"reason": "Again"}, JSON).status_code == 409


def test_bulk_reports_each_row(admin_client_, make_student):
    pending, approved = make_student(1, status="pending"), make_student(2)
    data = {"action": "approve", "ids": [pending.pk, approved.pk, 999999]}
    results = admin_client_.post("/api/v1/students/bulk", data, JSON).json()["results"]
    assert [r["ok"] for r in results] == [True, False, False]


def test_bulk_page_updates_year_and_shows_failures(admin_client_, make_student):
    one, two = make_student(1), make_student(2)
    data = {"action": "update", "year": "3", "ids": [one.pk, two.pk]}
    assert admin_client_.post("/manage/students/bulk?year=1", data).status_code == 302
    assert set(StudentProfile.objects.values_list("year", flat=True)) == {3}
    failed = admin_client_.post("/manage/students/bulk", {"action": "approve", "ids": [one.pk]})
    assert "already approved" in failed.content.decode()


@pytest.mark.parametrize(
    "data",
    [{"action": "approve"}, {"action": "reject", "ids": [1]}, {"action": "update", "ids": [1]}],
)
def test_incomplete_bulk_is_refused(admin_client_, data):
    assert admin_client_.post("/api/v1/students/bulk", data, JSON).status_code == 400
    assert admin_client_.post("/manage/students/bulk", data).status_code == 400


def test_admin_edit_is_audited_and_unique(admin_client_, make_student):
    one, _ = make_student(1), make_student(2)
    url = f"/api/v1/students/{one.pk}"
    assert admin_client_.patch(url, {"section": "c"}, JSON).json()["section"] == "C"
    assert AuditLog.objects.get(action="student.updated").changes == {"section": ["A", "C"]}
    assert admin_client_.patch(url, {"roll_number": "CSE-002"}, JSON).status_code == 409
    Department.objects.update(is_active=False)
    assert admin_client_.patch(url, {"section": "d"}, JSON).status_code == 200


def test_list_filters_search_and_paging(admin_client_, make_student):
    for n in range(1, 4):
        make_student(n, status="pending" if n == 3 else "approved")

    def rolls(query):
        data = admin_client_.get(f"/api/v1/students?{query}").json()
        return [s["roll_number"] for s in data["results"]]

    assert rolls("status=pending") == ["CSE-003"]
    assert rolls("search=s2@") == ["CSE-002"]
    assert rolls("ordering=roll_number&page_size=2&page=2") == ["CSE-003"]
    assert admin_client_.get("/api/v1/students?year=99").status_code == 400
    assert admin_client_.get("/api/v1/students?page=x").status_code == 400


def test_list_query_count_does_not_grow(admin_client_, make_student, django_assert_max_num_queries):
    for n in range(1, 21):
        make_student(n)
    with django_assert_max_num_queries(8):
        assert admin_client_.get("/manage/students").status_code == 200


def test_names_are_escaped(admin_client_, make_student):
    user = make_student()
    User.objects.filter(pk=user.pk).update(full_name="<script>x</script>")
    for url in (reverse("students"), reverse("student-detail", args=[user.pk])):
        assert "<script>x" not in admin_client_.get(url).content.decode()


# Roster


def upload(text):
    return SimpleUploadedFile("r.csv", text if isinstance(text, bytes) else text.encode())


def test_roster_marks_matches_and_can_be_updated(admin, admin_client_, make_student):
    make_student(1, status="pending")
    make_student(2, status="pending")
    text = "\ufeffRoll_Number,Email\ncse-001,S1@example.test\nCSE-002,wrong@example.test\n"
    assert admin_client_.post("/manage/students/roster", {"file": upload(text)}).status_code == 302
    matched = admin_client_.get("/api/v1/students?roster=match").json()["results"]
    assert [s["roll_number"] for s in matched] == ["CSE-001"]
    services.import_roster(admin, upload("roll_number,email\nCSE-002,s2@example.test\n"))
    assert RosterEntry.objects.count() == 2
    assert admin_client_.get("/api/v1/students?roster=match").json()["count"] == 2
    assert User.objects.filter(registration_status="pending").count() == 2


@pytest.mark.parametrize(
    "text",
    [
        "",
        "name,mail\na,b\n",
        "roll_number,email\n",
        "roll_number,email\nA-1,a@example.test\nA-2,bad\n",
        "roll_number,email\nA-1,a@example.test\nA-1,b@example.test\n",
        "roll_number,email\nA-1\n",
        b"\xff\xfe\x00",
    ],
)
def test_bad_roster_imports_nothing(admin_client_, text):
    response = admin_client_.post("/manage/students/roster", {"file": upload(text)})
    assert response.status_code == 200
    assert not RosterEntry.objects.exists()


# Audit


def test_audit_rows_cannot_be_changed_or_deleted(admin, make_student):
    user = make_student(status="pending")
    services.approve_student(admin, user.pk)
    log = AuditLog.objects.first()
    for change in (
        log.save,
        log.delete,
        AuditLog.objects.all().delete,
        lambda: AuditLog.objects.update(action="x"),
    ):
        with pytest.raises(AppendOnlyError):
            change()


def test_audit_never_contains_passwords(client, admin_client_, department):
    client.post("/register", registration(department))
    assert PASSWORD not in str(list(AuditLog.objects.values()))
    page = admin_client_.get("/manage/audit-log?action=student.registered")
    assert "student.registered" in page.content.decode()


def test_expired_sessions_are_cleared(make_student):
    live, old = Client(), Client()
    live.force_login(make_student(1))
    old.force_login(make_student(2))
    Session.objects.filter(pk=old.session.session_key).update(expire_date=timezone.now())
    tasks.clear_expired_sessions()
    assert list(Session.objects.values_list("pk", flat=True)) == [live.session.session_key]


# Email verification


def verify_path(mailoutbox):
    return re.search(r"http://\S+?(/register/verify/\S+)", mailoutbox[-1].body).group(1)


@pytest.fixture
def registered(client, department, mailoutbox, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        client.post("/register", registration(department))
    return User.objects.get(email="new@example.test"), verify_path(mailoutbox)


def test_approval_waits_for_a_verified_email(client, admin_client_, registered):
    user, path = registered
    approve = f"/api/v1/students/{user.pk}/approve"
    assert admin_client_.post(approve).status_code == 409
    assert client.get(path).status_code == 200
    user.refresh_from_db()
    assert user.email_verified_at is None  # opening the link is not enough
    assert "Email verified" in client.post(path, {"password": PASSWORD}).content.decode()
    assert AuditLog.objects.filter(action="student.email_verified").count() == 1
    assert admin_client_.post(approve).json()["email_verified"] is True
    assert client.get(path).status_code == 400


def test_verification_needs_the_registration_password(client, registered, settings):
    settings.LOGIN_LIMIT_ACCOUNT_AND_IP = 2
    user, path = registered
    for _ in range(2):
        assert "not the password" in client.post(path, {"password": "guess"}).content.decode()
    assert client.post(path, {"password": PASSWORD}).status_code == 429
    user.refresh_from_db()
    assert user.email_verified_at is None


def test_bad_verification_links_are_refused(client, registered, settings):
    user, path = registered
    assert client.get(path + "x").status_code == 400
    User.objects.filter(pk=user.pk).update(email="moved@example.test")
    assert client.get(path).status_code == 400
    User.objects.filter(pk=user.pk).update(email="new@example.test")
    settings.EMAIL_VERIFICATION_TIMEOUT = -1
    assert client.get(path).status_code == 400


def test_verification_through_the_api(client, registered):
    user, path = registered
    data = {"token": path.rsplit("/", 1)[1], "password": "wrong"}
    assert client.post("/api/v1/auth/verify", data, JSON).status_code == 400
    data["password"] = PASSWORD
    assert client.post("/api/v1/auth/verify", data, JSON).status_code == 204
    user.refresh_from_db()
    assert user.email_verified_at


def test_resend_never_reveals_accounts_and_is_limited(client, make_student, mailoutbox):
    make_student(1, status="pending", verified=False)
    make_student(2)
    pages = {
        client.post("/register/verify", {"email": email}).content
        for email in ("s1@example.test", "s2@example.test", "nobody@example.test")
    }
    assert len(pages) == 1
    assert [m.to for m in mailoutbox] == [["s1@example.test"]]
    for _ in range(5):
        client.post("/register/verify", {"email": "s1@example.test"})
    assert len(mailoutbox) == 3


def test_unverified_registration_does_not_block_the_real_student(client, department, make_student):
    squatter = make_student(1, status="pending", verified=False)
    data = registration(department, roll_number="CSE-001")
    assert client.post("/api/v1/auth/register", data, JSON).status_code == 201
    squatter.refresh_from_db()
    assert squatter.email == "new@example.test"
    User.objects.update(email_verified_at=timezone.now())
    assert client.post("/api/v1/auth/register", data, JSON).status_code == 409


def test_changing_a_pending_email_needs_verification_again(admin_client_, make_student):
    pending, approved = make_student(1, status="pending"), make_student(2)
    for user, verified in ((pending, False), (approved, True)):
        data = {"email": f"changed{user.pk}@example.test"}
        response = admin_client_.patch(f"/api/v1/students/{user.pk}", data, JSON)
        assert response.json()["email_verified"] is verified
