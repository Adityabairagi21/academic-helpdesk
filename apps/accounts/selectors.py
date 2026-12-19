from django.db.models import Exists, OuterRef, Q

from apps.core.permissions import require_admin

from .models import RosterEntry, User

ORDERINGS = {
    "newest": ("-created_at", "-id"),
    "oldest": ("created_at", "id"),
    "name": ("full_name", "id"),
    "roll_number": ("student_profile__roll_number",),
}
LOOKUPS = {
    "status": "registration_status",
    "department": "student_profile__department",
    "course": "student_profile__course__iexact",
    "branch": "student_profile__branch__iexact",
    "year": "student_profile__year",
}


def students(actor):
    require_admin(actor)
    match = RosterEntry.objects.filter(
        roll_number=OuterRef("student_profile__roll_number"), email=OuterRef("email")
    )
    return (
        User.objects.filter(role=User.Role.STUDENT)
        .select_related("student_profile__department", "reviewed_by")
        .annotate(roster_match=Exists(match))
    )


def list_students(actor, filters):
    """`filters` is the cleaned data of StudentFilterForm."""
    found = students(actor)
    for name, lookup in LOOKUPS.items():
        if filters.get(name):
            found = found.filter(**{lookup: filters[name]})
    if filters.get("active"):
        found = found.filter(is_active=filters["active"] == "yes")
    if filters.get("verified"):
        found = found.filter(email_verified_at__isnull=filters["verified"] == "no")
    if filters.get("roster"):
        found = found.filter(roster_match=filters["roster"] == "match")
    if search := filters.get("search"):
        found = found.filter(
            Q(full_name__icontains=search)
            | Q(email__icontains=search)
            | Q(student_profile__roll_number__icontains=search)
        )
    return found.order_by(*ORDERINGS[filters.get("ordering") or "newest"])


def list_staff(actor, filters=None):
    require_admin(actor)
    filters = filters or {}
    found = User.objects.filter(role=User.Role.STAFF).select_related("staff_profile__department")
    if filters.get("department"):
        found = found.filter(staff_profile__department=filters["department"])
    if filters.get("active"):
        found = found.filter(is_active=filters["active"] == "yes")
    if search := filters.get("search"):
        found = found.filter(
            Q(full_name__icontains=search)
            | Q(email__icontains=search)
            | Q(staff_profile__employee_code__icontains=search)
        )
    return found.order_by("full_name", "id")
