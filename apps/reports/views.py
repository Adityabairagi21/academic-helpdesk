from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.models import User
from apps.audit.services import record as audit
from apps.core.pages import filter_query
from apps.core.permissions import role_required

from . import export, figures, health
from .forms import PeriodForm, QueryReportForm

TABS = [("overview", "Overview"), ("queries", "Queries"), ("documents", "Documents")]
TABS += [("rag", "Assistant")]


def form_for(name, data):
    # Dates are all that the other reports can be filtered by.
    return (QueryReportForm if name in ("queries", "query-list") else PeriodForm)(data)


def allowed(user, name):
    """Staff see their own work, Admins everything else."""
    if name not in figures.REPORTS:
        return False
    return user.role == (User.Role.STAFF if name == "my-work" else User.Role.ADMIN)


@never_cache
@role_required("staff", "admin")
@require_GET
def report(request, name):
    if not allowed(request.user, name) or name == "query-list":
        raise Http404
    form = form_for(name, request.GET)
    found = figures.REPORTS[name](request.user, form.cleaned_data) if form.is_valid() else None
    for table in found.tables if found else []:
        if table.bar is not None:
            table.most = max((row[table.bar] for row in table.rows), default=0) or 1
    context = {
        "name": name,
        "tabs": TABS if request.user.role == "admin" else [],
        "filter_form": form,
        "report": found,
        "query": filter_query(request),
    }
    return render(request, "reports/report.html", context, status=200 if found else 400)


def export_response(user, name, extension, form):
    audit("report.exported", user, actor=user, changes={"report": name, "format": extension})
    return export.response(figures.REPORTS[name](user, form.cleaned_data), name, extension)


@never_cache
@role_required("staff", "admin")
@require_GET
def report_export(request, name, extension):
    form = form_for(name, request.GET)
    if not allowed(request.user, name) or extension not in export.FORMATS or not form.is_valid():
        raise Http404
    return export_response(request.user, name, extension, form)


@never_cache
@role_required("admin")
@require_GET
def system(request):
    return render(request, "reports/system.html", {"health": health.check()})
