from django.contrib.auth.backends import ModelBackend


class ApprovedUserBackend(ModelBackend):
    """Also runs on every request, so deactivation takes effect immediately."""

    def user_can_authenticate(self, user):
        return user.can_sign_in
