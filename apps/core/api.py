from collections.abc import Mapping

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler

from .exceptions import ConflictError, ThrottledError
from .logging import request_id_var


def error(code, message, http_status, fields=None):
    return Response(
        {
            "error": {
                "code": code,
                "message": message,
                "fields": fields or {},
                "request_id": request_id_var.get(),
            }
        },
        status=http_status,
    )


def exception_handler(exc, context):
    if isinstance(exc, ConflictError):
        return error("conflict", str(exc), status.HTTP_409_CONFLICT)
    if isinstance(exc, ThrottledError):
        response = error("throttled", str(exc), status.HTTP_429_TOO_MANY_REQUESTS)
        response["Retry-After"] = str(exc.retry_after)
        return response
    original = drf_handler(exc, context)
    if original is None:
        return None
    if isinstance(exc, Http404):
        code, message = "not_found", "Not found."
    elif isinstance(exc, PermissionDenied):
        code, message = "permission_denied", "You do not have permission to do this."
    else:
        code = getattr(exc, "default_code", "error")
        message = str(exc.detail) if isinstance(exc.detail, str) else "The request is not valid."
    response = error(code, message, original.status_code)
    for header in ("WWW-Authenticate", "Retry-After"):
        if header in original:
            response[header] = original[header]
    return response


def body(request):
    if not isinstance(request.data, Mapping | dict):
        raise exceptions.ParseError("A JSON object is required.")
    return request.data


def invalid(form):
    fields = {name: [str(e) for e in errors] for name, errors in form.errors.items()}
    return error("invalid", "Check the highlighted fields.", status.HTTP_400_BAD_REQUEST, fields)


def paginated(request, queryset, serialize):
    def number(name, default, maximum):
        try:
            return min(max(int(request.query_params.get(name, default)), 1), maximum)
        except ValueError:
            raise exceptions.ParseError(f"{name} must be a number.") from None

    paginator = Paginator(queryset, number("page_size", 25, 100))
    page = paginator.get_page(number("page", 1, 1_000_000))
    return Response(
        {
            "count": paginator.count,
            "page": page.number,
            "pages": paginator.num_pages,
            "results": [serialize(item) for item in page],
        }
    )
