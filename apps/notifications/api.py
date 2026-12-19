from django.shortcuts import get_object_or_404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import body, invalid, paginated
from apps.core.permissions import IsAdmin, has_role

from . import services
from .forms import AnnouncementForm, AnnouncementTextForm
from .models import Announcement
from .selectors import my_notifications, visible_announcements


def notification_data(item):
    return {
        "id": item.pk,
        "event": item.event,
        "title": item.title,
        "link": item.link,
        "read_at": item.read_at,
        "created_at": item.created_at,
    }


def announcement_data(item, user):
    data = {
        "id": item.pk,
        "title": item.title,
        "body": item.body,
        "department": item.department.name if item.department else None,
        "created_at": item.created_at,
    }
    if has_role(user, "admin"):
        data |= {"audience": item.audience, "is_active": item.is_active}
    return data


class Notifications(APIView):
    def get(self, request):
        unread = request.query_params.get("unread") in ("1", "true")
        return paginated(request, my_notifications(request.user, unread=unread), notification_data)


class ReadNotification(APIView):
    def post(self, request, pk):
        item = get_object_or_404(my_notifications(request.user), pk=pk)
        services.mark_read(request.user, pk=pk)
        item.refresh_from_db()
        return Response(notification_data(item))


class ReadAll(APIView):
    def post(self, request):
        return Response({"marked": services.mark_read(request.user)})


class AdminWrites(APIView):
    def get_permissions(self):
        return super().get_permissions() if self.request.method == "GET" else [IsAdmin()]


class Announcements(AdminWrites):
    def get(self, request):
        found = visible_announcements(request.user)
        return paginated(request, found, lambda item: announcement_data(item, request.user))

    def post(self, request):
        form = AnnouncementForm({"audience": "all"} | dict(body(request).items()))
        if not form.is_valid():
            return invalid(form)
        item = services.publish_announcement(request.user, **form.cleaned_data)
        return Response(announcement_data(item, request.user), status=status.HTTP_201_CREATED)


class AnnouncementDetail(AdminWrites):
    def patch(self, request, pk):
        item = get_object_or_404(Announcement, pk=pk)
        sent, extra = dict(body(request).items()), {}
        if set(sent) - {"title", "body", "is_active"}:
            raise exceptions.ParseError("Only title, body and is_active can be changed.")
        if "is_active" in sent:
            if not isinstance(sent["is_active"], bool):
                raise exceptions.ParseError("is_active must be true or false.")
            extra["is_active"] = sent.pop("is_active")
        form = AnnouncementTextForm({"title": item.title, "body": item.body} | sent, instance=item)
        if not form.is_valid():
            return invalid(form)
        item = services.update_announcement(request.user, pk, form.cleaned_data | extra)
        return Response(announcement_data(item, request.user))
