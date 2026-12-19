from rest_framework.authentication import SessionAuthentication


class SessionAuth(SessionAuthentication):
    """Adds a challenge header so signed-out requests get 401 instead of 403."""

    def authenticate_header(self, request):
        return "Session"
