from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import body, invalid, paginated
from apps.core.permissions import has_role

from . import workflow
from .actions import ACTIONS
from .forms import QueryFilterForm, QueryForm
from .models import HelpdeskQuery
from .selectors import list_queries, visible_queries
from .views import attachment_response


def ref(item):
    return {"id": item.pk, "name": item.name} if item else None


def staff_name(profile):
    return profile.user.full_name if profile else None


def query_data(query, user):
    """Students get a version without internal fields."""
    data = {
        "id": query.pk,
        "query_number": query.query_number,
        "subject": query.subject,
        "description": query.description,
        "category": ref(query.category),
        "department": ref(query.department),
        "assigned_staff": staff_name(query.assigned_staff),
        "status": query.status,
        "lock_version": query.lock_version,
        "created_at": query.created_at,
        "resolved_at": query.resolved_at,
        "closed_at": query.closed_at,
        "allowed_actions": sorted(workflow.allowed_actions(user, query)),
    }
    if user.role != "student":
        profile = query.student.student_profile
        data |= {
            "priority": query.priority,
            "student": {
                "full_name": query.student.full_name,
                "roll_number": profile.roll_number,
                "course": profile.course,
                "email": query.student.email,
                "mobile": profile.mobile,
            },
        }
    return data


def attachment_data(item):
    return {"id": item.pk, "name": item.original_name, "size": item.size}


def message_data(message):
    return {
        "id": message.pk,
        "kind": message.kind,
        "sender": message.sender.full_name,
        "sender_role": message.sender_role,
        "body": message.body,
        "created_at": message.created_at,
        "attachments": [attachment_data(item) for item in message.attachments.all()],
    }


class QueryView(APIView):
    def query(self, pk):
        return get_object_or_404(visible_queries(self.request.user), pk=pk)

    def run(self, pk, action):
        request = self.request
        if request.user.role not in workflow.RULES[action]:
            self.permission_denied(request)
        query, data = self.query(pk), body(request)
        form_class, service = ACTIONS[action]
        if action == "classify":
            current = {"category": query.category_id, "priority": query.priority}
            data = current | dict(data.items())
        form = form_class(data, request.FILES, actor=request.user, query=query)
        if not form.is_valid():
            return invalid(form)
        try:
            changed = service(request.user, pk, **form.cleaned_data)
        except HelpdeskQuery.DoesNotExist:
            raise Http404 from None
        return Response(query_data(changed, request.user))


class Queries(QueryView):
    def get(self, request):
        form = QueryFilterForm(request.query_params, actor=request.user)
        if not form.is_valid():
            return invalid(form)
        found = list_queries(request.user, form.cleaned_data)
        return paginated(request, found, lambda query: query_data(query, request.user))

    def post(self, request):
        if not has_role(request.user, "student"):
            self.permission_denied(request)
        form = QueryForm(body(request), request.FILES)
        if not form.is_valid():
            return invalid(form)
        query = workflow.submit_query(request.user, **form.cleaned_data)
        return Response(query_data(query, request.user), status=status.HTTP_201_CREATED)


class QueryDetail(QueryView):
    def get(self, request, pk):
        query = self.query(pk)
        files = query.attachments.filter(message=None)
        data = query_data(query, request.user)
        return Response(data | {"attachments": [attachment_data(item) for item in files]})


class Messages(QueryView):
    def get(self, request, pk):
        thread = self.query(pk).messages.select_related("sender").prefetch_related("attachments")
        return paginated(request, thread, message_data)

    def post(self, request, pk):
        return self.run(pk, "reply")


class History(QueryView):
    def get(self, request, pk):
        query = self.query(pk)
        data = {
            "status": [
                {
                    "from": row.from_status,
                    "to": row.to_status,
                    "by": row.changed_by.full_name if row.changed_by else "System",
                    "remarks": row.remarks,
                    "at": row.created_at,
                }
                for row in query.status_history.select_related("changed_by")
            ]
        }
        if request.user.role != "student":
            rows = query.assignment_history.select_related(
                "to_department", "from_staff__user", "to_staff__user", "changed_by"
            )
            data["assignment"] = [
                {
                    "action": row.action,
                    "department": ref(row.to_department),
                    "from_staff": staff_name(row.from_staff),
                    "to_staff": staff_name(row.to_staff),
                    "by": row.changed_by.full_name if row.changed_by else "System",
                    "reason": row.reason,
                    "at": row.created_at,
                }
                for row in rows
            ]
        return Response(data)


class Action(QueryView):
    action = ""

    def post(self, request, pk):
        return self.run(pk, self.action)


class Classification(QueryView):
    def patch(self, request, pk):
        return self.run(pk, "classify")


class Feedback(QueryView):
    def put(self, request, pk):
        return self.run(pk, "feedback")


class Attachment(APIView):
    def get(self, request, pk):
        return attachment_response(request.user, pk)
