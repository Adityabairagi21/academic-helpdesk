"""The only code that may change a query's status or officer. See docs/04 section 4.2.

Lock order is always the query row, then the officer's user row.
"""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.accounts.models import StaffProfile, User
from apps.audit.services import record as audit
from apps.core.changes import apply_changes
from apps.core.exceptions import ConflictError, ThrottledError
from apps.core.files import removed_on_error
from apps.core.permissions import has_role
from apps.institution.system_settings import get_settings

from . import notify
from .attachments import store_files
from .models import (
    HelpdeskQuery,
    QueryAssignmentHistory,
    QueryMessage,
    QueryStatusHistory,
    ServiceFeedback,
    Status,
)
from .selectors import visible_queries
from .signals import query_classified, query_submitted

Action = QueryAssignmentHistory.Action
Kind = QueryMessage.Kind

TRANSITIONS = {
    Status.PENDING: {Status.ASSIGNED, Status.CLOSED},
    Status.ASSIGNED: {Status.IN_PROGRESS, Status.PENDING},
    Status.IN_PROGRESS: {
        Status.AWAITING_STUDENT,
        Status.RESOLVED,
        Status.PENDING,
        Status.ASSIGNED,
    },
    Status.AWAITING_STUDENT: {
        Status.IN_PROGRESS,
        Status.RESOLVED,
        Status.PENDING,
        Status.ASSIGNED,
    },
    Status.RESOLVED: {Status.CLOSED, Status.REOPENED},
    Status.CLOSED: {Status.REOPENED},
    Status.REOPENED: {Status.IN_PROGRESS, Status.ASSIGNED, Status.PENDING},
}

WITH_OFFICER = {
    Status.ASSIGNED,
    Status.IN_PROGRESS,
    Status.AWAITING_STUDENT,
    Status.REOPENED,
}
OPEN = WITH_OFFICER | {Status.PENDING}
FINISHED = {Status.RESOLVED, Status.CLOSED}

# Who may do what, and in which statuses. Pages use the same table to decide what to show.
RULES = {
    "reply": {"student": OPEN, "staff": WITH_OFFICER},
    "start": {"staff": {Status.ASSIGNED, Status.AWAITING_STUDENT, Status.REOPENED}},
    "request-information": {"staff": {Status.IN_PROGRESS}},
    "resolve": {"staff": {Status.IN_PROGRESS, Status.AWAITING_STUDENT}},
    "forward": {"staff": WITH_OFFICER, "admin": OPEN},
    "assign": {"admin": OPEN},
    "close": {"student": {Status.RESOLVED}, "admin": {Status.PENDING}},
    "reopen": {"student": FINISHED},
    "classify": {"staff": WITH_OFFICER, "admin": OPEN},
    "feedback": {"student": FINISHED},
}


def reopen_deadline(query):
    """Last moment a closed query can be reopened, or None while there is no limit."""
    if query.closed_at is None:
        return None
    return query.closed_at + timedelta(days=get_settings()["reopen_days"])


def allowed_actions(actor, query):
    allowed = {name for name, roles in RULES.items() if query.status in roles.get(actor.role, ())}
    deadline = reopen_deadline(query)
    if deadline and timezone.now() > deadline:
        allowed.discard("reopen")
    if query.resolved_at is None:
        allowed.discard("feedback")
    return allowed


def _locked(actor, pk, action, lock_version=None):
    if actor.role not in RULES[action]:
        raise PermissionDenied
    query = visible_queries(actor).select_for_update(of=("self",)).get(pk=pk)
    if lock_version is not None and query.lock_version != lock_version:
        raise ConflictError(
            "This query changed after you opened it. Check the latest details, then try again."
        )
    if action not in allowed_actions(actor, query):
        raise ConflictError(
            f"This cannot be done while the query is {query.get_status_display().lower()}."
        )
    return query


def _move(query, to, actor, remarks=""):
    if to not in TRANSITIONS[query.status]:
        raise ConflictError(f"A query cannot go from {query.status} to {to}.")
    old, query.status = query.status, to
    if to == Status.RESOLVED:
        query.resolved_at = timezone.now()
    elif to == Status.CLOSED:
        query.closed_at = timezone.now()
    elif to == Status.REOPENED:
        query.resolved_at = query.closed_at = None
    row = QueryStatusHistory.objects.create(
        query=query, from_status=old, to_status=to, changed_by=actor, remarks=remarks
    )
    audit("query.status_changed", query, actor=actor, changes={"status": [str(old), str(to)]})
    if to == Status.CLOSED:
        notify.closed(query, actor, row)


def _save(query):
    query.lock_version += 1
    query.save()


def _set_officer(query, action, actor, *, department, staff, reason=""):
    row = QueryAssignmentHistory.objects.create(
        query=query,
        action=action,
        from_department=query.department,
        to_department=department,
        from_staff=query.assigned_staff,
        to_staff=staff,
        changed_by=actor,
        reason=reason,
    )
    changes = {
        "department": [str(query.department or ""), str(department or "")],
        "officer": [str(query.assigned_staff or ""), str(staff or "")],
    }
    audit(f"query.{action.value}", query, actor=actor, changes=changes)
    query.department, query.assigned_staff = department, staff
    if staff:
        notify.assigned(query, row)
    elif action == Action.FORWARDED:
        notify.forwarded(query, row)


def _available_officer(user_id):
    """Lock the account, so it cannot be deactivated or moved while a query is handed to it."""
    user = User.objects.select_for_update().get(pk=user_id, role=User.Role.STAFF)
    return StaffProfile.objects.select_related("department").get(user=user), user.can_sign_in


def _auto_assign(query, *, exclude=None):
    """Give a Pending query to the least busy officer. Otherwise it waits for an Admin."""
    if query.department is None or get_settings()["assignment_mode"] != "auto":
        return
    candidates = (
        StaffProfile.objects.filter(department=query.department, user__is_active=True)
        .exclude(pk=exclude)
        .annotate(
            open_queries=Count(
                "queries", filter=Q(queries__resolved_at=None, queries__closed_at=None)
            )
        )
        .order_by("open_queries", "pk")
        .values_list("user_id", flat=True)
    )
    for user_id in candidates:
        officer, available = _available_officer(user_id)
        if available and officer.department_id == query.department_id:
            _set_officer(query, Action.ASSIGNED, None, department=query.department, staff=officer)
            _move(query, Status.ASSIGNED, None)
            return


def _add_message(stored, query, sender, body, files=(), kind=Kind.REPLY):
    message = QueryMessage.objects.create(
        query=query, sender=sender, sender_role=sender.role, kind=kind, body=body
    )
    store_files(stored, files, query=query, uploaded_by=sender, message=message)
    notify.message_added(query, message)


def submit_query(student, *, client_token, subject, description, category, files=()):
    if not has_role(student, "student"):
        raise PermissionDenied
    mine = HelpdeskQuery.objects.filter(student=student)
    if existing := mine.filter(client_token=client_token).first():
        return existing
    since = timezone.now() - timedelta(days=1)
    if mine.filter(created_at__gte=since).count() >= settings.QUERY_LIMIT_PER_DAY:
        raise ThrottledError(60 * 60)
    try:
        with removed_on_error() as stored, transaction.atomic():
            query = HelpdeskQuery.objects.create(
                student=student,
                client_token=client_token,
                subject=subject,
                description=description,
                category=category,
                department=category.department if category else None,
            )
            query.query_number = f"Q{timezone.localtime().year}-{query.pk:06}"
            QueryStatusHistory.objects.create(
                query=query, to_status=Status.PENDING, changed_by=student
            )
            audit("query.submitted", query, actor=student)
            store_files(stored, files, query=query, uploaded_by=student)
            notify.submitted(query)
            _auto_assign(query)
            query.save()
            if query.status == Status.PENDING:
                notify.waiting(query)
            query_submitted.send(HelpdeskQuery, query=query)
            return query
    except IntegrityError:
        # The same form arrived twice at once, and the other request won.
        if existing := mine.filter(client_token=client_token).first():
            return existing
        raise ConflictError("This form was already used. Open a new one.") from None


def reply(actor, pk, *, body, files=(), **_):
    """Replies never fail on a stale page, so nobody loses a message they have typed."""
    with removed_on_error() as stored, transaction.atomic():
        query = _locked(actor, pk, "reply")
        _add_message(stored, query, actor, body, files)
        starts = {Status.ASSIGNED, Status.REOPENED}
        if actor.role == User.Role.STUDENT:
            starts = {Status.AWAITING_STUDENT}
        if query.status in starts:
            _move(query, Status.IN_PROGRESS, actor)
        _save(query)
        return query


@transaction.atomic
def start(actor, pk, *, lock_version):
    query = _locked(actor, pk, "start", lock_version)
    _move(query, Status.IN_PROGRESS, actor)
    _save(query)
    return query


def request_information(actor, pk, *, lock_version, body, files=()):
    return _message_and_move(
        actor,
        pk,
        "request-information",
        lock_version,
        body,
        files,
        Kind.INFORMATION_REQUEST,
        Status.AWAITING_STUDENT,
    )


def resolve(actor, pk, *, lock_version, body, files=()):
    return _message_and_move(
        actor, pk, "resolve", lock_version, body, files, Kind.RESOLUTION, Status.RESOLVED
    )


def _message_and_move(actor, pk, action, lock_version, body, files, kind, to):
    with removed_on_error() as stored, transaction.atomic():
        query = _locked(actor, pk, action, lock_version)
        _add_message(stored, query, actor, body, files, kind)
        _move(query, to, actor)
        _save(query)
        return query


@transaction.atomic
def forward(actor, pk, *, lock_version, department, reason):
    """Send the query back to Pending in a department, then apply the assignment rule."""
    query = _locked(actor, pk, "forward", lock_version)
    if not department.is_active:
        raise ConflictError(f"{department.name} is deactivated.")
    previous = query.assigned_staff_id
    _set_officer(query, Action.FORWARDED, actor, department=department, staff=None, reason=reason)
    if query.status != Status.PENDING:
        _move(query, Status.PENDING, actor, f"Forwarded to {department.name}")
    _auto_assign(query, exclude=previous)
    _save(query)
    if query.status == Status.PENDING:
        notify.waiting(query, actor=actor)
    return query


@transaction.atomic
def assign(actor, pk, *, lock_version, staff, reason=""):
    query = _locked(actor, pk, "assign", lock_version)
    officer, available = _available_officer(staff.pk)
    if not available:
        raise ConflictError("This staff account is deactivated.")
    if query.assigned_staff_id == officer.pk:
        raise ConflictError("This staff member already has the query.")
    action = Action.REASSIGNED if query.assigned_staff_id else Action.ASSIGNED
    _set_officer(query, action, actor, department=officer.department, staff=officer, reason=reason)
    if query.status != Status.ASSIGNED:
        _move(query, Status.ASSIGNED, actor)
    _save(query)
    return query


@transaction.atomic
def close(actor, pk, *, lock_version, reason=""):
    query = _locked(actor, pk, "close", lock_version)
    if actor.role == User.Role.ADMIN and not reason:
        raise ConflictError("Give a reason for closing this query.")
    _move(query, Status.CLOSED, actor, reason)
    _save(query)
    return query


@transaction.atomic
def reopen(actor, pk, *, lock_version, reason):
    query = _locked(actor, pk, "reopen", lock_version)
    _move(query, Status.REOPENED, actor)
    message = QueryMessage.objects.create(
        query=query, sender=actor, sender_role=actor.role, kind=Kind.REOPEN_REASON, body=reason
    )
    officer, available = query.assigned_staff, False
    if officer:
        officer, available = _available_officer(officer.user_id)
    if not available or officer.department_id != query.department_id:
        if officer:
            _set_officer(
                query,
                Action.RELEASED,
                None,
                department=query.department,
                staff=None,
                reason="The previous officer is no longer available.",
            )
        _move(query, Status.PENDING, None)
        _auto_assign(query)
        if query.status == Status.PENDING:
            notify.waiting(query)
    else:
        notify.message_added(query, message)
    _save(query)
    return query


@transaction.atomic
def classify(actor, pk, *, lock_version, category, priority):
    query = _locked(actor, pk, "classify", lock_version)
    changes = apply_changes(query, {"category": category, "priority": priority})
    if changes:
        audit("query.classified", query, actor=actor, changes=changes)
        _save(query)
    query_classified.send(HelpdeskQuery, query=query, actor=actor)
    return query


@transaction.atomic
def apply_suggestion(pk, *, category, priority):
    """Use the model's suggestion only where nobody has decided yet.

    A category the student chose stays. A missing one also decides the department, and the
    assignment rule then picks the officer.
    """
    query = HelpdeskQuery.objects.select_for_update().get(pk=pk)
    values = {}
    if priority and query.status in OPEN and query.priority == HelpdeskQuery.Priority.NORMAL:
        values["priority"] = priority
    undecided = query.category is None and query.department is None
    place = bool(category and undecided and query.status == Status.PENDING)
    if place:
        values["category"] = category
    changes = apply_changes(query, values)
    if not changes:
        return query
    audit("query.suggestion_applied", query, changes=changes)
    if place:
        query.department = category.department
        _auto_assign(query)
    _save(query)
    return query


@transaction.atomic
def give_feedback(actor, pk, *, rating, comment="", **_):
    query = _locked(actor, pk, "feedback")
    ServiceFeedback.objects.update_or_create(
        query=query, defaults={"rating": rating, "comment": comment}
    )
    return query


def close_expired():
    """Close resolved queries that the student never confirmed. Returns how many were closed."""
    days = get_settings()["auto_close_days"]
    due = Q(status=Status.RESOLVED, resolved_at__lte=timezone.now() - timedelta(days=days))
    closed = 0
    for pk in list(HelpdeskQuery.objects.filter(due).values_list("pk", flat=True)):
        with transaction.atomic():
            query = HelpdeskQuery.objects.select_for_update().filter(due, pk=pk).first()
            if query:
                _move(query, Status.CLOSED, None, f"Closed automatically after {days} days")
                _save(query)
                closed += 1
    return closed
