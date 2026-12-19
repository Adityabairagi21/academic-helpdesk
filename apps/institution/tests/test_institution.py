import re

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client

from apps.accounts import services as accounts
from apps.accounts.models import StaffProfile, User
from apps.audit.models import AuditLog
from apps.conftest import JSON, PASSWORD
from apps.core.exceptions import ConflictError
from apps.institution import services
from apps.institution.models import Department, Faq, QueryCategory, SystemSetting
from apps.institution.system_settings import get_settings

pytestmark = pytest.mark.django_db


@pytest.fixture
def category(department):
    return QueryCategory.objects.create(name="Fees", department=department)


@pytest.fixture
def faq(category):
    return Faq.objects.create(
        category=category, question="Where is my receipt?", answer="Line", keywords="bill"
    )


@pytest.fixture
def staff(admin, department):
    return accounts.create_staff(admin, staff_values(department))


def staff_values(department, **changes):
    return {
        "full_name": "Staff One",
        "email": "staff1@example.test",
        "department": department,
        "employee_code": "EMP-1",
        "designation": "Clerk",
    } | changes


# Departments and categories


def test_department_create_update_and_audit(admin_client_):
    created = admin_client_.post("/api/v1/departments", {"name": "Library", "code": "lib"}, JSON)
    assert created.status_code == 201
    assert created.json()["code"] == "LIB" and created.json()["is_active"] is True
    url = f"/api/v1/departments/{created.json()['id']}"
    assert admin_client_.patch(url, {"name": "Main Library"}, JSON).json()["name"] == "Main Library"
    log = AuditLog.objects.get(action="department.updated")
    assert log.changes == {"name": ["Library", "Main Library"]}


@pytest.mark.parametrize("bad", [{"code": "cse"}, {"name": "computer science"}, {"code": "a b"}])
def test_department_name_and_code_are_unique_and_clean(admin_client_, department, bad):
    data = {"name": "Other", "code": "OTH"} | bad
    assert admin_client_.post("/api/v1/departments", data, JSON).status_code == 400
    assert Department.objects.count() == 1


def test_department_in_use_cannot_be_deactivated(admin, admin_client_, department, category, staff):
    url = f"/api/v1/departments/{department.pk}"
    blocked = admin_client_.patch(url, {"is_active": False}, JSON)
    assert blocked.status_code == 409
    assert "1 active staff and 1 active" in blocked.json()["error"]["message"]
    accounts.set_staff_active(admin, staff.pk, False)
    assert admin_client_.patch(url, {"is_active": False}, JSON).status_code == 409
    services.update_record(admin, QueryCategory, category.pk, {"is_active": False})
    assert admin_client_.patch(url, {"is_active": False}, JSON).json()["is_active"] is False


def test_nothing_can_join_or_return_to_an_inactive_department(admin, department, category, staff):
    other = Department.objects.create(code="OTH", name="Other", is_active=False)
    with pytest.raises(ConflictError):
        services.create_record(admin, QueryCategory, {"name": "X", "department": other})
    with pytest.raises(ConflictError):
        services.update_record(admin, QueryCategory, category.pk, {"department": other})
    with pytest.raises(ConflictError):
        accounts.update_staff(admin, staff.pk, {"department": other})
    with pytest.raises(ConflictError):
        values = staff_values(other, email="b@example.test", employee_code="EMP-2")
        accounts.create_staff(admin, values)
    accounts.set_staff_active(admin, staff.pk, False)
    services.update_record(admin, QueryCategory, category.pk, {"is_active": False})
    services.update_record(admin, Department, department.pk, {"is_active": False})
    with pytest.raises(ConflictError):
        accounts.set_staff_active(admin, staff.pk, True)
    with pytest.raises(ConflictError):
        services.update_record(admin, QueryCategory, category.pk, {"is_active": True})


def test_category_may_have_no_department(admin_client_, category):
    url = f"/api/v1/categories/{category.pk}"
    assert admin_client_.patch(url, {"department": None}, JSON).json()["department"] is None


def test_is_active_must_be_a_boolean(admin_client_, category):
    url = f"/api/v1/categories/{category.pk}"
    assert admin_client_.patch(url, {"is_active": "false"}, JSON).status_code == 400


# FAQs


def test_people_see_active_faqs_in_active_categories_only(make_student, category, faq):
    Faq.objects.create(category=category, question="Hidden draft", answer="x", is_active=False)
    closed = QueryCategory.objects.create(name="Closed", is_active=False)
    hidden = Faq.objects.create(category=closed, question="Hidden category", answer="x")
    client = Client()
    client.force_login(make_student())
    data = client.get("/api/v1/faqs").json()
    assert [f["question"] for f in data["results"]] == [faq.question]
    assert "is_active" not in data["results"][0]
    assert client.get(f"/api/v1/faqs/{hidden.pk}").status_code == 404
    page = client.get("/faqs").content.decode()
    assert faq.question in page and "Hidden" not in page


@pytest.mark.parametrize(
    ("query", "count"),
    [("search=BILL", 1), ("search=receipt+where", 1), ("search=zzz", 0), ("category=999999", 0)],
)
def test_faq_search(admin_client_, faq, query, count):
    assert admin_client_.get(f"/api/v1/faqs?{query}").json()["count"] == count
    assert (faq.question in admin_client_.get(f"/faqs?{query}").content.decode()) == bool(count)


def test_faq_text_is_escaped(admin_client_, faq):
    Faq.objects.filter(pk=faq.pk).update(answer="<script>x</script>", question="<b>q</b>")
    for url in ("/faqs", "/manage/faqs", f"/manage/faqs/{faq.pk}"):
        html = admin_client_.get(url).content.decode()
        assert "<script>x" not in html and "<b>q" not in html


# Staff


def invite_path(mailoutbox):
    return re.search(r"http://\S+?(/password/reset/\S+)", mailoutbox[-1].body).group(1)


def test_new_staff_choose_a_password_from_the_invitation(
    admin_client_, department, mailoutbox, django_capture_on_commit_callbacks
):
    data = staff_values(department.pk, employee_code="emp-1")
    with django_capture_on_commit_callbacks(execute=True):
        created = admin_client_.post("/api/v1/staff", data, JSON)
    assert created.status_code == 201 and created.json()["employee_code"] == "EMP-1"
    assert mailoutbox[0].to == ["staff1@example.test"]
    user = User.objects.get(email="staff1@example.test")
    assert not user.has_usable_password()
    client = Client()
    page = client.get(invite_path(mailoutbox), follow=True).redirect_chain[-1][0]
    client.post(page, {"new_password1": PASSWORD, "new_password2": PASSWORD})
    client.post("/login", {"email": user.email, "password": PASSWORD})
    me = client.get("/api/v1/me").json()
    assert (me["role"], me["employee_code"]) == ("staff", "EMP-1")


def test_staff_duplicates_conflict(admin_client_, department, staff):
    for changes in ({"employee_code": "EMP-2"}, {"email": "other@example.test"}):
        data = staff_values(department.pk, **changes)
        assert admin_client_.post("/api/v1/staff", data, JSON).status_code == 409
    assert StaffProfile.objects.count() == 1


def test_staff_update_move_and_deactivate(admin_client_, staff):
    other = Department.objects.create(code="OTH", name="Other")
    url = f"/api/v1/staff/{staff.pk}"
    moved = admin_client_.patch(url, {"department": other.pk}, JSON)
    assert moved.json()["department"]["name"] == "Other"
    changes = AuditLog.objects.get(action="staff.updated").changes
    assert changes == {"department": ["Computer Science", "Other"]}
    client = Client()
    client.force_login(staff)
    assert client.get("/profile").status_code == 200
    assert admin_client_.post(f"{url}/deactivate").json()["is_active"] is False
    assert client.get("/api/v1/me").status_code == 401
    assert admin_client_.post(f"{url}/deactivate").status_code == 409


def test_staff_endpoints_do_not_reach_students_or_admins(admin, admin_client_, make_student):
    for user in (admin, make_student()):
        assert admin_client_.get(f"/api/v1/staff/{user.pk}").status_code == 404
        assert admin_client_.post(f"/api/v1/staff/{user.pk}/deactivate").status_code == 404
        assert admin_client_.post(f"/manage/staff/{user.pk}/active").status_code == 404


# Settings


def test_settings_have_defaults_and_changes_are_audited(admin_client_):
    assert get_settings() == {"assignment_mode": "auto", "auto_close_days": 7, "reopen_days": 14}
    changed = admin_client_.patch("/api/v1/settings", {"auto_close_days": 10}, JSON)
    assert changed.json()["auto_close_days"] == 10
    assert SystemSetting.objects.get().value == 10
    assert AuditLog.objects.get().changes == {"auto_close_days": [7, 10]}


@pytest.mark.parametrize(
    "bad", [{"auto_close_days": 0}, {"reopen_days": 1000}, {"assignment_mode": "random"}]
)
def test_bad_settings_are_refused(admin_client_, bad):
    assert admin_client_.patch("/api/v1/settings", bad, JSON).status_code == 400
    assert not SystemSetting.objects.exists()


# Permissions


@pytest.mark.parametrize("role", ["student", "staff", None])
def test_only_admin_manages(role, make_student, staff, department, category, faq):
    client = Client()
    if role:
        client.force_login(staff if role == "staff" else make_student())
    denied, page = (403, 403) if role else (401, 302)
    records = {"departments": department, "categories": category, "faqs": faq}
    for slug, record in records.items():
        assert client.get(f"/api/v1/{slug}").status_code == (200 if role else 401)
        assert client.post(f"/api/v1/{slug}", {}, JSON).status_code == denied
        assert client.patch(f"/api/v1/{slug}/{record.pk}", {}, JSON).status_code == denied
        for path in ("", "/new", f"/{record.pk}"):
            assert client.get(f"/manage/{slug}{path}").status_code == page
        assert client.post(f"/manage/{slug}/{record.pk}/active").status_code == page
    for path in ("staff", f"staff/{staff.pk}", "settings"):
        assert client.get(f"/api/v1/{path}").status_code == denied
        assert client.get(f"/manage/{path}").status_code == page
    assert client.post(f"/api/v1/staff/{staff.pk}/deactivate").status_code == denied
    assert client.post(f"/manage/staff/{staff.pk}/active").status_code == page
    assert client.get("/faqs").status_code == (200 if role else 302)


def test_services_check_the_role_themselves(make_student, department):
    student = make_student()
    for call in (
        lambda: services.create_record(student, Department, {"name": "X", "code": "X"}),
        lambda: services.update_record(student, Department, department.pk, {"name": "X"}),
        lambda: services.update_settings(student, {"reopen_days": 1}),
        lambda: accounts.create_staff(student, staff_values(department)),
    ):
        with pytest.raises(PermissionDenied):
            call()


# Pages


def test_admin_pages_create_edit_and_toggle(admin_client_, department):
    assert (
        admin_client_.post(
            "/manage/categories/new", {"name": "Exams", "department": department.pk}
        ).headers["Location"]
        == "/manage/categories"
    )
    category = QueryCategory.objects.get()
    url = f"/manage/categories/{category.pk}"
    admin_client_.post(url, {"name": "Examinations", "department": ""})
    category.refresh_from_db()
    assert (category.name, category.department) == ("Examinations", None)
    admin_client_.post(f"{url}/active", {"active": "no"})
    category.refresh_from_db()
    assert not category.is_active
    assert "Nothing matches" in admin_client_.get("/manage/categories?active=yes").content.decode()
    assert admin_client_.get("/manage/categories/999999").status_code == 404
    admin_client_.post("/manage/staff/new", staff_values(department.pk))
    assert "Staff One" in admin_client_.get("/manage/staff").content.decode()


@pytest.mark.parametrize("slug", ["categories", "faqs"])
def test_list_query_count_does_not_grow(
    admin_client_, department, slug, django_assert_max_num_queries
):
    for n in range(20):
        category = QueryCategory.objects.create(name=f"C{n}", department=department)
        Faq.objects.create(category=category, question=f"Q{n}", answer="x")
    with django_assert_max_num_queries(6):
        admin_client_.get(f"/manage/{slug}")
    with django_assert_max_num_queries(6):
        admin_client_.get(f"/api/v1/{slug}")
