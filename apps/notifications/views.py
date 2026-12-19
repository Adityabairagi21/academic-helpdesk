from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.exceptions import ConflictError
from apps.core.pages import PAGE_SIZE
from apps.core.permissions import role_required

from . import services
from .forms import AnnouncementForm, AnnouncementTextForm
from .models import Announcement
from .selectors import my_notifications, visible_announcements

ANY_ROLE = ("student", "staff", "admin")


@never_cache
@role_required(*ANY_ROLE)
@require_GET
def notification_list(request):
    page = Paginator(my_notifications(request.user), 25).get_page(request.GET.get("page"))
    return render(request, "notifications/list.html", {"page": page})


@role_required(*ANY_ROLE)
@require_POST
def notification_open(request, pk):
    notification = get_object_or_404(my_notifications(request.user), pk=pk)
    services.mark_read(request.user, pk=pk)
    return redirect(notification.link)


@role_required(*ANY_ROLE)
@require_POST
def notification_read_all(request):
    services.mark_read(request.user)
    return redirect("notifications")


@never_cache
@role_required(*ANY_ROLE)
@require_GET
def announcements(request):
    found = visible_announcements(request.user).filter(is_active=True)
    page = Paginator(found, 25).get_page(request.GET.get("page"))
    return render(request, "notifications/announcements.html", {"page": page})


@never_cache
@role_required("admin")
@require_GET
def manage_announcements(request):
    page = Paginator(visible_announcements(request.user), PAGE_SIZE).get_page(
        request.GET.get("page")
    )
    return render(request, "notifications/manage.html", {"page": page})


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def announcement_edit(request, pk=None):
    record = get_object_or_404(Announcement, pk=pk) if pk else None
    heading = record.title if record else "New announcement"
    form_class = AnnouncementTextForm if pk else AnnouncementForm
    form = form_class(request.POST or None, instance=record)
    if request.method == "POST" and form.is_valid():
        try:
            if pk:
                services.update_announcement(request.user, pk, form.cleaned_data)
                messages.success(request, "The announcement is saved.")
            else:
                services.publish_announcement(request.user, **form.cleaned_data)
                messages.success(request, "The announcement is published.")
            return redirect("manage-announcements")
        except ConflictError as exc:
            form.add_error(None, str(exc))
    context = {
        "form": form,
        "heading": heading,
        "back_url": reverse("manage-announcements"),
        "back_label": "Announcements",
        "record": record,
        "toggle_url": reverse("announcement-active", args=[pk]) if pk else "",
        "submit_label": "Save changes" if pk else "Publish",
    }
    return render(request, "institution/record_form.html", context)


@role_required("admin")
@require_POST
def announcement_active(request, pk):
    active = request.POST.get("active") == "yes"
    try:
        services.update_announcement(request.user, pk, {"is_active": active})
    except Announcement.DoesNotExist:
        raise Http404 from None
    shown = "visible again" if active else "hidden from students and staff"
    messages.success(request, f"The announcement is {shown}.")
    return redirect("announcement-edit", pk=pk)
