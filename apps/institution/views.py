from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.exceptions import ConflictError
from apps.core.pages import PAGE_SIZE, filter_query
from apps.core.permissions import role_required

from . import services
from .forms import SettingsForm
from .records import KINDS, list_records
from .system_settings import get_settings


@never_cache
@role_required("admin")
@require_GET
def record_list(request, slug):
    kind = KINDS[slug]
    search, active = request.GET.get("search", "")[:100], request.GET.get("active", "")
    found = list_records(request.user, kind, search=search, active=active)
    page = Paginator(found, PAGE_SIZE).get_page(request.GET.get("page"))
    rows = [
        {
            "record": record,
            "url": reverse(f"{slug}-edit", args=[record.pk]),
            "cells": [(label, getattr(record, name)) for label, name in kind.columns],
        }
        for record in page
    ]
    query = filter_query(request)
    context = {
        "kind": kind,
        "rows": rows,
        "page": page,
        "search": search,
        "active": active,
        "query": query,
        "filtered": bool(query),
        "list_url": reverse(slug),
        "new_url": reverse(f"{slug}-new"),
    }
    return render(request, "institution/record_list.html", context)


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def record_edit(request, slug, pk=None):
    kind = KINDS[slug]
    record = get_object_or_404(kind.model, pk=pk) if pk else None
    heading = str(record) if record else f"Add {kind.singular}"
    form = kind.form(request.POST or None, instance=record)
    if request.method == "POST" and form.is_valid():
        try:
            if pk:
                services.update_record(request.user, kind.model, pk, form.cleaned_data)
            else:
                services.create_record(request.user, kind.model, form.cleaned_data)
            messages.success(request, f"The {kind.singular} is saved.")
            return redirect(slug)
        except ConflictError as exc:
            form.add_error(None, str(exc))
    context = {
        "form": form,
        "heading": heading,
        "back_url": reverse(slug),
        "back_label": kind.title,
        "record": record,
        "toggle_url": reverse(f"{slug}-active", args=[pk]) if pk else "",
        "submit_label": "Save changes" if pk else f"Add {kind.singular}",
    }
    return render(request, "institution/record_form.html", context)


@role_required("admin")
@require_POST
def record_active(request, slug, pk):
    kind = KINDS[slug]
    active = request.POST.get("active") == "yes"
    try:
        services.update_record(request.user, kind.model, pk, {"is_active": active})
        done = "activated" if active else "deactivated"
        messages.success(request, f"The {kind.singular} is {done}.")
    except kind.model.DoesNotExist:
        raise Http404 from None
    except ConflictError as exc:
        messages.error(request, str(exc))
    return redirect(f"{slug}-edit", pk=pk)


@never_cache
@role_required("student", "staff", "admin")
@require_GET
def faqs(request):
    """What people read. Admins see the same active FAQs here and edit them under Manage FAQs."""
    search, category = request.GET.get("search", "")[:100], request.GET.get("category", "")
    chosen = int(category) if category.isascii() and category.isdigit() else None
    kind = KINDS["faqs"]
    visible = list_records(request.user, kind, search=search, category=chosen).filter(
        kind.visible, is_active=True
    )
    categories = (
        KINDS["categories"]
        .model.objects.filter(is_active=True, faqs__is_active=True)
        .distinct()
        .order_by("name")
    )
    query = filter_query(request)
    context = {
        "page": Paginator(visible, 25).get_page(request.GET.get("page")),
        "categories": categories,
        "search": search,
        "chosen": chosen,
        "query": query,
        "filtered": bool(query),
    }
    return render(request, "institution/faqs.html", context)


@never_cache
@role_required("admin")
@require_http_methods(["GET", "POST"])
def settings_page(request):
    form = SettingsForm(request.POST or None, initial=get_settings())
    if request.method == "POST" and form.is_valid():
        services.update_settings(request.user, form.cleaned_data)
        messages.success(request, "Settings are saved.")
        return redirect("settings")
    return render(request, "institution/settings.html", {"form": form})
