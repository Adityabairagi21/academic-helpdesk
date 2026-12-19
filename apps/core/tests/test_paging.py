import pytest

from apps.accounts.models import User
from apps.core.paging import Paginator

pytestmark = pytest.mark.django_db


@pytest.fixture
def people():
    for n in range(7):
        User.objects.create(email=f"p{n}@example.test", full_name=f"Person {n}")
    return User.objects.filter(full_name__startswith="Person").order_by("-full_name")


def test_pages_keep_the_order_and_lose_nobody(people):
    paginator = Paginator(people, 3)
    names = [user.full_name for page in paginator for user in page]
    assert names == [f"Person {n}" for n in range(6, -1, -1)]
    assert paginator.count == 7


def test_odd_page_numbers_are_handled(people):
    paginator = Paginator(people, 3)
    assert paginator.get_page("x").number == 1
    assert paginator.get_page(99).number == 3
    assert list(Paginator(people.none(), 3).get_page(1)) == []
