from django.forms import model_to_dict
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import body, invalid, paginated
from apps.core.permissions import IsAdmin, has_role

from . import services
from .forms import SettingsForm
from .records import KINDS, list_records
from .system_settings import get_settings


class RecordView(APIView):
    """Any signed-in role may read; only an Admin may write."""

    slug = ""

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return super().get_permissions()
        return [IsAdmin()]

    @property
    def kind(self):
        return KINDS[self.slug]

    def data(self, record):
        data = self.kind.serialize(record)
        if has_role(self.request.user, "admin"):
            data["is_active"] = record.is_active
        return data


class RecordList(RecordView):
    def get(self, request):
        params = request.query_params
        category = params.get("category", "")
        if category and not (category.isascii() and category.isdigit()):
            raise exceptions.ParseError("category must be a number.")
        found = list_records(
            request.user,
            self.kind,
            search=params.get("search", "")[:100],
            active=params.get("active", ""),
            category=int(category) if category else None,
        )
        return paginated(request, found, self.data)

    def post(self, request):
        form = self.kind.form(body(request))
        if not form.is_valid():
            return invalid(form)
        record = services.create_record(request.user, self.kind.model, form.cleaned_data)
        return Response(self.data(record), status=status.HTTP_201_CREATED)


class RecordDetail(RecordView):
    def record(self, pk):
        return get_object_or_404(list_records(self.request.user, self.kind), pk=pk)

    def get(self, request, pk):
        return Response(self.data(self.record(pk)))

    def patch(self, request, pk):
        record, sent = self.record(pk), dict(body(request).items())
        extra = {}
        if "is_active" in sent:
            if not isinstance(sent["is_active"], bool):
                raise exceptions.ParseError("is_active must be true or false.")
            extra["is_active"] = sent.pop("is_active")
        form = self.kind.form(model_to_dict(record) | sent, instance=record)
        if not form.is_valid():
            return invalid(form)
        services.update_record(request.user, self.kind.model, pk, form.cleaned_data | extra)
        return Response(self.data(self.record(pk)))


class Settings(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(get_settings())

    def patch(self, request):
        form = SettingsForm(get_settings() | dict(body(request).items()))
        if not form.is_valid():
            return invalid(form)
        return Response(services.update_settings(request.user, form.cleaned_data))
