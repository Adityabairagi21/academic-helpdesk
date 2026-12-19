from django.db.models import Q

from apps.core.permissions import has_role

from .models import Announcement, Notification


def my_notifications(user, *, unread=False):
    found = Notification.objects.filter(recipient=user, in_app=True)
    return found.filter(read_at=None) if unread else found


def visible_announcements(user):
    """Worked out when read, so people who join later also see current announcements."""
    found = Announcement.objects.select_related("department", "published_by")
    if has_role(user, "admin"):
        return found
    if has_role(user, "student"):
        audience, department = "students", user.student_profile.department_id
    elif has_role(user, "staff"):
        audience, department = "staff", user.staff_profile.department_id
    else:
        return found.none()
    return found.filter(
        Q(department=None) | Q(department=department),
        is_active=True,
        audience__in=["all", audience],
    )
