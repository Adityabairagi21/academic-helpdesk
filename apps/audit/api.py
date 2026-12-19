from rest_framework.views import APIView

from apps.core.api import paginated
from apps.core.permissions import IsAdmin

from .selectors import list_audit_logs

FIELDS = (
    "id",
    "actor_label",
    "action",
    "object_type",
    "object_id",
    "changes",
    "ip",
    "request_id",
    "created_at",
)


class AuditLogs(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        params = request.query_params
        logs = list_audit_logs(
            request.user, search=params.get("search", ""), action=params.get("action", "")
        )
        return paginated(request, logs, lambda log: {name: getattr(log, name) for name in FIELDS})
