from django.db.models import Q

from apps.core.permissions import require_admin

from .models import AuditLog


def list_audit_logs(actor, *, search="", action=""):
    require_admin(actor)
    logs = AuditLog.objects.all()
    if search:
        logs = logs.filter(Q(actor_label__icontains=search) | Q(request_id=search))
    if action:
        logs = logs.filter(action=action)
    return logs
