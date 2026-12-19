from django.utils.functional import SimpleLazyObject

from .selectors import my_notifications

MOST = 100


def unread_count(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    # Counting stops at 100, so a long unread list costs no more than a short one.
    return {
        "unread_notifications": SimpleLazyObject(
            lambda: my_notifications(user, unread=True).order_by()[:MOST].count()
        )
    }
