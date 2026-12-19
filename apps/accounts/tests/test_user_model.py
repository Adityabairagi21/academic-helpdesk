import pytest
from django.db import IntegrityError, transaction

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


def make(email="a@example.test", **fields):
    return User.objects.create_user(email, "a-long-password", full_name="Test User", **fields)


def test_new_user_is_a_pending_student_who_cannot_sign_in():
    user = make()
    assert (user.role, user.registration_status) == ("student", "pending")
    assert not user.can_sign_in
    assert user.check_password("a-long-password")


def test_email_is_unique_regardless_of_case():
    make("Person@Example.test")
    with pytest.raises(IntegrityError), transaction.atomic():
        make("person@example.TEST")
    assert User.objects.get_by_natural_key(" PERSON@example.test ").email == "person@example.test"


def test_email_is_required():
    with pytest.raises(ValueError, match="required"):
        make("")


@pytest.mark.parametrize("field", ["role", "registration_status"])
def test_database_rejects_unknown_values(field):
    user = make()
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.filter(pk=user.pk).update(**{field: "bogus"})


def test_superuser_is_an_approved_admin_until_deactivated():
    user = User.objects.create_superuser("root@example.test", "a-long-password", full_name="Root")
    assert user.role == User.Role.ADMIN
    assert user.can_sign_in
    user.is_active = False
    assert not user.can_sign_in
