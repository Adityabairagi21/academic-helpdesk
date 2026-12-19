from apps.core.logging import client_ip_var, request_id_var

from .models import AuditLog


def record(action, obj, *, actor=None, changes=None):
    """Write one audit row. Call it inside the transaction that makes the change."""
    return AuditLog.objects.create(
        actor=actor,
        actor_label=actor.email if actor else "system",
        action=action,
        object_type=obj._meta.model_name,
        object_id=obj.pk,
        changes=changes or {},
        ip=client_ip_var.get(),
        request_id=request_id_var.get(),
    )
