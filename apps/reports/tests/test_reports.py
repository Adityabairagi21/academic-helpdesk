"""Every expected figure here was worked out by hand from the rows that `period` creates."""

import io
import uuid
from datetime import datetime, timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone

from apps.accounts import services as accounts
from apps.ai.models import LlmModelConfiguration
from apps.assistant.models import ChatAnswerFeedback, ChatMessage, ChatSession
from apps.audit.models import AuditLog
from apps.conftest import JSON
from apps.helpdesk.models import HelpdeskQuery, ServiceFeedback
from apps.institution.models import Department, QueryCategory
from apps.reports import figures, health
from apps.reports.export import safe
from apps.reports.forms import PeriodForm

pytestmark = pytest.mark.django_db
PERIOD = "?date_from=2026-03-01&date_to=2026-03-03"


def at(day, hour=12):
    return timezone.make_aware(datetime(2026, 3, day, hour))


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def officer(admin, department):
    return accounts.create_staff(
        admin,
        {
            "full_name": "Officer",
            "email": "officer@example.test",
            "department": department,
            "employee_code": "E-1",
            "designation": "Clerk",
        },
    )


@pytest.fixture
def period(make_student, officer, department):
    """Four queries from 1 to 3 March, and one just outside on each side."""
    student = make_student(1)
    fees = QueryCategory.objects.create(name="Fees", department=department)
    library = Department.objects.create(code="LIB", name="Library")

    def query(sent, *, hours=None, stars=None, where=department, staff=None, status="pending"):
        item = HelpdeskQuery.objects.create(
            client_token=uuid.uuid4(),
            student=student,
            subject="=1+1",
            description="x",
            category=fees if where == department else None,
            department=where,
            assigned_staff=staff,
            status=status,
            resolved_at=sent + timedelta(hours=hours) if hours else None,
        )
        item.query_number = f"Q{item.pk}"
        item.save()
        HelpdeskQuery.objects.filter(pk=item.pk).update(created_at=sent)
        if stars:
            ServiceFeedback.objects.create(query=item, rating=stars, comment="Thanks")
        return item

    mine = officer.staff_profile
    query(at(1, 0), hours=2, stars=5, staff=mine, status="resolved")
    query(at(1), hours=4, stars=2, staff=mine, status="resolved")
    query(at(3, 23), staff=mine, status="assigned")
    query(at(2), where=library)
    query(at(1, 0) - timedelta(minutes=1), hours=100, stars=1, staff=mine, status="resolved")
    query(at(4, 0), staff=mine, status="assigned")
    return student


def filters(**extra):
    return {"date_from": at(1).date(), "date_to": at(3).date()} | extra


def tables(report):
    return {table.title: table.rows for table in report.tables}


def test_query_figures(period, admin):
    report = figures.queries(admin, filters())
    assert dict(report.figures) == {
        "Queries sent": 4,
        "Still open": 2,
        "Resolved": 2,
        "Average time to resolve": "3.0 hours",
        "Average rating": "3.5 of 5",
    }
    found = tables(report)
    assert found["By department"] == [
        ["Computer Science", 3, 1, "3.0 hours", "3.5 of 5"],
        ["Library", 1, 1, "No data", "No ratings"],
    ]
    assert found["By category"][1][:3] == ["No category", 1, 1]
    assert found["By staff member"] == [["Officer", 3, 1, "3.0 hours", "3.5 of 5"]]
    assert found["By day"] == [["03 Mar 2026", 1], ["02 Mar 2026", 1], ["01 Mar 2026", 2]]
    assert dict(found["By status"])["Resolved"] == 2


def test_filters_apply_to_every_figure(period, admin):
    library = Department.objects.get(code="LIB")
    report = figures.queries(admin, filters(department=library))
    assert dict(report.figures)["Queries sent"] == 1
    assert sum(n for _, n in tables(report)["By day"]) == 1
    report = figures.queries(admin, filters(status="resolved"))
    assert dict(report.figures)["Queries sent"] == 2


def test_assistant_figures(make_student, admin):
    students = [make_student(1), make_student(2)]

    def answer(student, outcome, ms, helpful=None, day=2):
        session = ChatSession.objects.create(user=student, title="t")
        asked = ChatMessage.objects.create(session=session, role="user", content="Where is it?")
        item = ChatMessage.objects.create(
            session=session, role="assistant", question=asked, outcome=outcome, latency_ms=ms
        )
        ChatMessage.objects.filter(pk=item.pk).update(created_at=at(day))
        if helpful is not None:
            ChatAnswerFeedback.objects.create(message=item, helpful=helpful)

    answer(students[0], "answered", 1000, True)
    answer(students[0], "answered", 2000, False)
    answer(students[0], "answered", 9000)
    answer(students[1], "insufficient_evidence", 50)
    answer(students[1], "answered", 60000, True, day=9)
    report = figures.assistant(admin, filters())
    found = dict(report.figures)
    assert found["Questions"] == 4 and found["Students who asked"] == 2
    assert found["Answered"] == "75%" and found["Rated helpful"] == "50%"
    assert found["Typical time for an answer"] == "2.0 s"
    assert found["Slowest 5% take at least"] == "9.0 s"
    assert tables(report)["Latest questions without an answer"] == [["Where is it?", "02 Mar 2026"]]


def test_staff_see_only_their_own_work(period, officer, admin, department):
    report = figures.my_work(officer, filters())
    found = dict(report.figures)
    assert found["Sent in this period"] == 3 and found["Open with you now"] == 2
    assert len(tables(report)["Comments from students"]) == 2
    other = accounts.create_staff(
        admin,
        {
            "full_name": "Other",
            "email": "other@example.test",
            "department": department,
            "employee_code": "E-2",
            "designation": "Clerk",
        },
    )
    assert dict(figures.my_work(other, filters()).figures)["Sent in this period"] == 0


def test_every_report_works_without_data(admin, officer):
    for name, build in figures.REPORTS.items():
        build(officer if name == "my-work" else admin, filters())


def test_services_check_the_role_themselves(officer, admin):
    for name, build in figures.REPORTS.items():
        with pytest.raises(PermissionDenied):
            build(admin if name == "my-work" else officer, filters())


@pytest.mark.parametrize("name", ["overview", "queries", "documents", "rag", "my-work"])
def test_pages_and_api_by_role(period, admin, officer, name):
    own = name == "my-work"
    allowed, refused = (officer, admin) if own else (admin, officer)
    assert client_for(allowed).get(f"/reports/{name}{PERIOD}").status_code == 200
    assert client_for(allowed).get(f"/api/v1/reports/{name}{PERIOD}").json()["figures"]
    assert client_for(refused).get(f"/reports/{name}").status_code == 404
    assert client_for(refused).get(f"/api/v1/reports/{name}").status_code == 403
    student = client_for(period)
    assert student.get(f"/reports/{name}").status_code == 403
    assert student.get(f"/api/v1/reports/{name}/export").status_code == 403


def test_dates():
    today = timezone.localdate()
    form = PeriodForm({})
    assert form.is_valid() and form.cleaned_data["date_to"] == today
    assert (today - form.cleaned_data["date_from"]).days == 29
    form = PeriodForm({"date_to": "2026-03-30"})
    assert form.is_valid() and str(form.cleaned_data["date_from"]) == "2026-03-01"
    assert not PeriodForm({"date_from": "2026-03-02", "date_to": "2026-03-01"}).is_valid()
    assert not PeriodForm({"date_from": "2020-01-01"}).is_valid()
    assert not PeriodForm({"date_from": "soon"}).is_valid()


def test_wrong_dates_show_a_message(admin):
    client = client_for(admin)
    assert client.get("/reports/queries?date_from=2020-01-01").status_code == 400
    assert client.get("/api/v1/reports/queries?date_from=x").status_code == 400
    assert client.get("/reports/queries/export.csv?date_from=x").status_code == 404
    assert client.get("/reports/queries/export.pdf").status_code == 404


# Export


def test_csv_export_is_safe_and_recorded(period, admin):
    response = client_for(admin).get(f"/reports/query-list/export.csv{PERIOD}")
    text = response.content.decode("utf-8-sig")
    assert len(text.strip().splitlines()) == 5
    assert "'=1+1" in text and ",=1+1" not in text
    assert "attachment" in response["Content-Disposition"]
    assert period.full_name not in text and period.email not in text
    assert AuditLog.objects.get(action="report.exported").changes["report"] == "query-list"


def test_excel_export(period, admin):
    from openpyxl import load_workbook

    url = f"/api/v1/reports/queries/export{PERIOD}&format=xlsx"
    book = load_workbook(io.BytesIO(client_for(admin).get(url).content))
    assert book.sheetnames[:2] == ["Summary", "By status"]
    assert [cell.value for cell in book["Summary"][2]] == ["Queries sent", 4]


@pytest.mark.parametrize("value", ["=1", "+1", "-1", "@x", " =1", "\t=1"])
def test_formulas_are_escaped(value):
    assert safe(value).startswith("'")


def test_ordinary_cells_are_unchanged():
    assert [safe(v) for v in ("Fee = 5", 5, None, "उपस्थिति")] == ["Fee = 5", 5, "", "उपस्थिति"]


# System status and model settings


@pytest.fixture
def ollama(monkeypatch):
    monkeypatch.setattr(health, "_chroma", lambda: True)
    monkeypatch.setattr(
        health, "installed_models", lambda: ["qwen3:4b-instruct-2507-q4_K_M", "other:1b"]
    )


def test_health(admin, officer, ollama, monkeypatch):
    data = client_for(admin).get("/api/v1/system/health").json()
    assert data["status"] == "ok" and set(data["queues"]) == set(health.QUEUES)
    monkeypatch.setattr(health, "installed_models", lambda: None)
    data = client_for(admin).get("/api/v1/system/health").json()
    assert data["status"] == "degraded" and not data["parts"]["ollama"]
    assert "Down" in client_for(admin).get("/manage/system").content.decode()
    assert client_for(officer).get("/api/v1/system/health").status_code == 403


def test_model_configuration(admin, officer, ollama):
    client, url = client_for(admin), "/api/v1/llm-configurations"
    assert client.get(url).json()[0]["purpose"] == "default"
    changed = client.patch(url, {"model_name": "other:1b", "timeout_s": 60}, content_type=JSON)
    assert changed.json()["model_name"] == "other:1b"
    assert LlmModelConfiguration.objects.get().timeout_s == 60
    assert AuditLog.objects.filter(action="llm.configured").exists()
    for wrong in ({"model_name": "missing"}, {"temperature": 9}, {"context_tokens": 10}):
        assert client.patch(url, wrong, content_type=JSON).status_code == 400
    assert client.patch(url, {"purpose": "x"}, content_type=JSON).status_code == 404
    assert client_for(officer).get(url).status_code == 403
