"""The numbers behind every report. Each report is a list of figures and a list of tables.

A query belongs to the day it was sent, so the totals of a period never change when a query is
resolved later.
"""

from dataclasses import dataclass, field
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Q
from django.db.models.functions import TruncDate

from apps.accounts.models import User
from apps.assistant.models import ChatMessage, ChatMessageSource
from apps.core.dates import between
from apps.core.permissions import has_role, require_admin
from apps.helpdesk.models import HelpdeskQuery, QueryAssignmentHistory, ServiceFeedback
from apps.knowledge.models import DocumentChunk, DocumentVersion, KnowledgeDocument
from apps.triage.models import QueryAnalysis, QueryResponseDraft

TOP = 10
OPEN = Q(resolved_at=None, closed_at=None)
Outcome = ChatMessage.Outcome


@dataclass
class Table:
    title: str
    columns: list
    rows: list
    # Which column holds the number that the bar beside each row shows.
    bar: int | None = None
    note: str = ""


@dataclass
class Report:
    title: str
    figures: list = field(default_factory=list)
    tables: list = field(default_factory=list)


def share(part, whole):
    return f"{100 * part / whole:.0f}%" if whole else "No data"


def duration(value):
    """A length of time in the largest useful unit."""
    if value is None:
        return "No data"
    hours = value.total_seconds() / 3600
    if hours < 1:
        return f"{hours * 60:.0f} min"
    return f"{hours:.1f} hours" if hours < 48 else f"{hours / 24:.1f} days"


def rating(value):
    return f"{value:.1f} of 5" if value is not None else "No ratings"


# From sending to the resolution in force. A query closed without one is not counted.
TIME_TAKEN = Avg(
    ExpressionWrapper(F("resolved_at") - F("created_at"), output_field=DurationField()),
    filter=Q(resolved_at__isnull=False),
)


def _queries(filters):
    found = HelpdeskQuery.objects.filter(
        **between("created_at", filters["date_from"], filters["date_to"])
    )
    for name in ("department", "category", "status"):
        if filters.get(name):
            found = found.filter(**{name: filters[name]})
    return found


def _per_day(queryset, filters):
    """One row for each day, also for days without any."""
    counts = dict(
        queryset.order_by()
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(n=Count("pk"))
        .values_list("day", "n")
    )
    day, rows = filters["date_to"], []
    while day >= filters["date_from"]:
        rows.append([f"{day:%d %b %Y}", counts.get(day, 0)])
        day -= timedelta(days=1)
    return rows


def _grouped(queries, name, empty):
    rows = (
        queries.order_by()
        .values(name)
        .annotate(
            total=Count("pk"),
            open=Count("pk", filter=OPEN),
            taken=TIME_TAKEN,
            stars=Avg("feedback__rating"),
        )
        .order_by("-total", name)
    )
    return [
        [
            row[name] or empty,
            row["total"],
            row["open"],
            duration(row["taken"]),
            rating(row["stars"]),
        ]
        for row in rows
    ]


GROUP_COLUMNS = ["Queries", "Still open", "Average time to resolve", "Rating"]


def queries(actor, filters):
    require_admin(actor)
    found = _queries(filters)
    total = found.aggregate(
        n=Count("pk"),
        open=Count("pk", filter=OPEN),
        resolved=Count("pk", filter=Q(resolved_at__isnull=False)),
        taken=TIME_TAKEN,
        stars=Avg("feedback__rating"),
    )
    statuses = dict(found.order_by().values_list("status").annotate(n=Count("pk")))
    priorities = dict(found.order_by().values_list("priority").annotate(n=Count("pk")))
    staff = found.filter(assigned_staff__isnull=False)
    return Report(
        "Queries",
        [
            ("Queries sent", total["n"]),
            ("Still open", total["open"]),
            ("Resolved", total["resolved"]),
            ("Average time to resolve", duration(total["taken"])),
            ("Average rating", rating(total["stars"])),
        ],
        [
            Table(
                "By status",
                ["Status", "Queries"],
                [[label, statuses.get(key, 0)] for key, label in HelpdeskQuery.Status.choices],
                bar=1,
            ),
            Table(
                "By department",
                ["Department", *GROUP_COLUMNS],
                _grouped(found, "department__name", "Not decided"),
            ),
            Table(
                "By category",
                ["Category", *GROUP_COLUMNS],
                _grouped(found, "category__name", "No category"),
            ),
            Table(
                "By priority",
                ["Priority", "Queries"],
                [[label, priorities.get(key, 0)] for key, label in HelpdeskQuery.Priority.choices],
                bar=1,
            ),
            Table(
                "By staff member",
                ["Staff member", *GROUP_COLUMNS],
                _grouped(staff, "assigned_staff__user__full_name", ""),
                note="Counted for the person who has the query now.",
            ),
            Table("By day", ["Day", "Queries"], _per_day(found, filters), bar=1),
        ],
    )


def overview(actor, filters):
    require_admin(actor)
    found = _queries(filters)
    sent = found.aggregate(
        n=Count("pk"),
        open=Count("pk", filter=OPEN),
        taken=TIME_TAKEN,
        stars=Avg("feedback__rating"),
    )
    asked = _answers(filters).aggregate(
        n=Count("pk"), answered=Count("pk", filter=Q(outcome=Outcome.ANSWERED))
    )
    waiting = HelpdeskQuery.objects.filter(status=HelpdeskQuery.Status.PENDING).count()
    registrations = User.objects.filter(
        role=User.Role.STUDENT, registration_status="pending"
    ).count()
    return Report(
        "Overview",
        [
            ("Queries sent", sent["n"]),
            ("Of these, still open", sent["open"]),
            ("Average time to resolve", duration(sent["taken"])),
            ("Average rating", rating(sent["stars"])),
            ("Questions to the assistant", asked["n"]),
            ("Answered by the assistant", share(asked["answered"], asked["n"])),
            ("Waiting for assignment now", waiting),
            ("Registrations waiting now", registrations),
        ],
        [
            Table("Queries by day", ["Day", "Queries"], _per_day(found, filters), bar=1),
            Table(
                "Queries by department",
                ["Department", *GROUP_COLUMNS],
                _grouped(found, "department__name", "Not decided"),
            ),
        ],
    )


def documents(actor, filters):
    """What is in the knowledge base now, and how often it was used in the period."""
    require_admin(actor)
    versions = dict(
        DocumentVersion.objects.order_by().values_list("status").annotate(n=Count("pk"))
    )
    live = KnowledgeDocument.objects.filter(is_active=True, current_version__isnull=False)
    used = (
        ChatMessageSource.objects.filter(
            **between("message__created_at", filters["date_from"], filters["date_to"])
        )
        .order_by()
        .values("document__title")
        .annotate(n=Count("message", distinct=True))
        .order_by("-n", "document__title")
    )
    cited = {row["document__title"]: row["n"] for row in used}
    unused = [title for title in live.values_list("title", flat=True) if title not in cited]
    return Report(
        "Documents",
        [
            ("Documents in use", live.count()),
            (
                "Searchable parts",
                DocumentChunk.objects.filter(
                    version__document__in=live, version=F("version__document__current_version")
                ).count(),
            ),
            ("Waiting for review", versions.get("needs_review", 0)),
            ("Failed", versions.get("failed", 0)),
        ],
        [
            Table(
                "Most used in answers",
                ["Document", "Answers"],
                [[title, n] for title, n in list(cited.items())[:TOP]],
                bar=1,
            ),
            Table("Not used in any answer", ["Document"], [[title] for title in unused[:50]]),
            Table(
                "Versions by status",
                ["Status", "Versions"],
                [[label, versions.get(key, 0)] for key, label in DocumentVersion.Status.choices],
                bar=1,
            ),
        ],
    )


def _answers(filters):
    return ChatMessage.objects.filter(
        role=ChatMessage.Role.ASSISTANT,
        status=ChatMessage.Status.DONE,
        **between("created_at", filters["date_from"], filters["date_to"]),
    )


def _percentile(queryset, name, part):
    """Read by position in the database, so no list of every answer is loaded."""
    ordered = queryset.filter(**{f"{name}__isnull": False}).order_by(name)
    count = ordered.count()
    if not count:
        return None
    return ordered.values_list(name, flat=True)[min(int(count * part), count - 1)]


def seconds(value):
    return "No data" if value is None else f"{value / 1000:.1f} s"


def assistant(actor, filters):
    require_admin(actor)
    found = _answers(filters)
    total = found.aggregate(
        n=Count("pk"),
        helpful=Count("pk", filter=Q(feedback__helpful=True)),
        rated=Count("feedback"),
        sent=Count("helpdesk_query"),
        students=Count("session__user", distinct=True),
    )
    outcomes = dict(found.order_by().values_list("outcome").annotate(n=Count("pk")))
    answered = found.filter(outcome=Outcome.ANSWERED)
    days = between("created_at", filters["date_from"], filters["date_to"])
    analysed = QueryAnalysis.objects.filter(status="done", **days)
    checked = analysed.filter(reviewed_by__isnull=False)
    agreed = checked.filter(query__category=F("suggested_category")).count()
    drafts = dict(
        QueryResponseDraft.objects.filter(**days)
        .order_by()
        .values_list("status")
        .annotate(n=Count("pk"))
    )
    unanswered = (
        found.filter(outcome=Outcome.INSUFFICIENT)
        .order_by("-id")
        .values_list("question__content", "created_at")[:25]
    )
    return Report(
        "Assistant",
        [
            ("Questions", total["n"]),
            ("Students who asked", total["students"]),
            ("Answered", share(outcomes.get(Outcome.ANSWERED, 0), total["n"])),
            ("Rated helpful", share(total["helpful"], total["rated"])),
            ("Sent on to the helpdesk", total["sent"]),
            ("Typical time for an answer", seconds(_percentile(answered, "latency_ms", 0.5))),
            ("Slowest 5% take at least", seconds(_percentile(answered, "latency_ms", 0.95))),
        ],
        [
            Table(
                "By result",
                ["Result", "Questions"],
                [[label, outcomes.get(key, 0)] for key, label in Outcome.choices if key],
                bar=1,
            ),
            Table(
                "Latest questions without an answer",
                ["Question", "Asked"],
                [[text, f"{at:%d %b %Y}"] for text, at in unanswered],
                note="These show which documents or FAQs are missing.",
            ),
            Table(
                "AI for staff",
                ["Measure", "Value"],
                [
                    ["Queries analysed", analysed.count()],
                    ["Suggested category kept by staff", share(agreed, checked.count())],
                    ["Suggested replies requested", sum(drafts.values())],
                    ["Suggested replies sent", drafts.get("posted", 0)],
                ],
                note="Kept is measured on queries whose category a person has saved.",
            ),
            Table("By day", ["Day", "Questions"], _per_day(found, filters), bar=1),
        ],
    )


def my_work(actor, filters):
    if not has_role(actor, "staff"):
        raise PermissionDenied
    profile = actor.staff_profile
    mine = _queries(filters).filter(assigned_staff=profile)
    total = mine.aggregate(
        n=Count("pk"),
        resolved=Count("pk", filter=Q(resolved_at__isnull=False)),
        taken=TIME_TAKEN,
        stars=Avg("feedback__rating"),
    )
    open_now = HelpdeskQuery.objects.filter(OPEN, assigned_staff=profile)
    forwarded = QueryAssignmentHistory.objects.filter(
        action=QueryAssignmentHistory.Action.FORWARDED,
        from_staff=profile,
        **between("created_at", filters["date_from"], filters["date_to"]),
    ).count()
    statuses = dict(mine.order_by().values_list("status").annotate(n=Count("pk")))
    comments = (
        ServiceFeedback.objects.filter(query__in=mine)
        .exclude(comment="")
        .order_by("-id")
        .values_list("query__query_number", "rating", "comment")[:TOP]
    )
    return Report(
        "My work",
        [
            ("Open with you now", open_now.count()),
            ("Sent in this period", total["n"]),
            ("Resolved", total["resolved"]),
            ("Average time to resolve", duration(total["taken"])),
            ("Average rating", rating(total["stars"])),
            ("Forwarded to others", forwarded),
        ],
        [
            Table(
                "By status",
                ["Status", "Queries"],
                [[label, statuses.get(key, 0)] for key, label in HelpdeskQuery.Status.choices],
                bar=1,
            ),
            Table("Comments from students", ["Query", "Rating", "Comment"], [*map(list, comments)]),
        ],
    )


MOST_ROWS = 20_000


def query_list(actor, filters):
    """Every query of the period, for export. Student names and contacts are left out."""
    require_admin(actor)
    found = _queries(filters).order_by("id")
    rows = found.values_list(
        "query_number",
        "subject",
        "status",
        "priority",
        "department__name",
        "category__name",
        "assigned_staff__user__full_name",
        "created_at",
        "resolved_at",
        "feedback__rating",
    )[:MOST_ROWS]
    columns = [
        "Query",
        "Subject",
        "Status",
        "Priority",
        "Department",
        "Category",
        "Staff member",
        "Sent",
        "Resolved",
        "Rating",
    ]
    note = f"Only the first {MOST_ROWS} queries." if found.count() > MOST_ROWS else ""
    return Report("Query list", [], [Table("Queries", columns, [list(r) for r in rows], note=note)])


REPORTS = {
    "overview": overview,
    "queries": queries,
    "documents": documents,
    "rag": assistant,
    "my-work": my_work,
    "query-list": query_list,
}
