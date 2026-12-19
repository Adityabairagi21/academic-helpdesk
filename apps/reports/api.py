from django.db import transaction
from django.http import Http404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai.forms import ConfigurationForm
from apps.ai.models import LlmModelConfiguration
from apps.audit.services import record as audit
from apps.core.api import body, error, invalid
from apps.core.changes import apply_changes
from apps.core.permissions import IsAdmin, has_role

from . import export, figures, health
from .views import allowed, export_response, form_for


class ReportView(APIView):
    def form(self, request, name):
        if not has_role(request.user, "staff", "admin"):
            self.permission_denied(request)
        if name not in figures.REPORTS:
            raise Http404
        if not allowed(request.user, name):
            self.permission_denied(request)
        return form_for(name, request.query_params.dict())


class Report(ReportView):
    def get(self, request, name):
        form = self.form(request, name)
        if not form.is_valid():
            return invalid(form)
        found = figures.REPORTS[name](request.user, form.cleaned_data)
        return Response(
            {
                "title": found.title,
                "date_from": form.cleaned_data["date_from"],
                "date_to": form.cleaned_data["date_to"],
                "figures": [{"name": label, "value": value} for label, value in found.figures],
                "tables": [
                    {"title": t.title, "columns": t.columns, "rows": t.rows, "note": t.note}
                    for t in found.tables
                ],
            }
        )


class Export(ReportView):
    def get(self, request, name):
        form = self.form(request, name)
        extension = request.query_params.get("format", "csv")
        if extension not in export.FORMATS:
            return error("invalid", "format must be csv or xlsx.", 400)
        if not form.is_valid():
            return invalid(form)
        return export_response(request.user, name, extension, form)


class Health(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(health.check())


def configuration_data(item):
    names = ("purpose", "model_name", "temperature", "context_tokens", "timeout_s")
    return {"id": item.pk} | {name: getattr(item, name) for name in names}


class Configurations(APIView):
    """Which model does which job. A change applies to the next question."""

    permission_classes = [IsAdmin]

    def get(self, request):
        found = LlmModelConfiguration.objects.filter(is_active=True).order_by("id")
        return Response([configuration_data(item) for item in found])

    def patch(self, request):
        data = body(request)
        with transaction.atomic():
            item = (
                LlmModelConfiguration.objects.select_for_update()
                .filter(is_active=True, purpose=data.get("purpose", "default"))
                .first()
            )
            if item is None:
                raise Http404
            form = ConfigurationForm(configuration_data(item) | dict(data.items()))
            if form.is_valid():
                models = health.installed_models()
                name = form.cleaned_data["model_name"]
                if name != item.model_name and name not in (models or []):
                    form.add_error("model_name", "This model is not installed in Ollama.")
            if not form.is_valid():
                return invalid(form)
            changes = apply_changes(item, form.cleaned_data)
            if changes:
                item.save()
                audit("llm.configured", item, actor=request.user, changes=changes)
        return Response(configuration_data(item))
