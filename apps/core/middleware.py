import ipaddress
import re
import uuid

from .logging import client_ip_var, request_id_var

SAFE_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


def client_ip(request):
    """Nginx overwrites X-Real-IP, and it is the only public way to reach the web process."""
    for value in (request.headers.get("X-Real-IP"), request.META.get("REMOTE_ADDR")):
        try:
            return str(ipaddress.ip_address(value or ""))
        except ValueError:
            continue
    return None


class RequestIdMiddleware:
    """Give every request an id that appears in logs, tasks, audit rows and the response."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        supplied = request.headers.get("X-Request-ID", "")
        request.request_id = supplied if SAFE_ID.fullmatch(supplied) else uuid.uuid4().hex
        id_token = request_id_var.set(request.request_id)
        ip_token = client_ip_var.set(client_ip(request))
        try:
            response = self.get_response(request)
        finally:
            request_id_var.reset(id_token)
            client_ip_var.reset(ip_token)
        response["X-Request-ID"] = request.request_id
        return response
