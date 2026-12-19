from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission


def has_role(user, *roles):
    return user.is_authenticated and user.can_sign_in and user.role in roles


def require_admin(user):
    if not has_role(user, "admin"):
        raise PermissionDenied


def role_required(*roles):
    """Page guard: signed-out visitors go to sign in, the wrong role gets 403."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not has_role(request.user, *roles):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, "admin")
