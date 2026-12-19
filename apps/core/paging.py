"""Paging that stays fast on large tables."""

from django.core.paginator import Paginator as DjangoPaginator
from django.db.models import QuerySet


class Paginator(DjangoPaginator):
    """Chooses the rows of a page first and reads their related records after that.

    In one statement, MySQL may join every row in the table before it keeps 25 of them.
    """

    def page(self, number):
        if not isinstance(self.object_list, QuerySet):
            return super().page(number)
        number = self.validate_number(number)
        first = (number - 1) * self.per_page
        last = first + self.per_page
        if last + self.orphans >= self.count:
            last = self.count
        chosen = self.object_list.select_related(None).prefetch_related(None)
        ids = list(chosen.values_list("pk", flat=True)[first:last])
        return self._get_page(list(self.object_list.filter(pk__in=ids)), number, self)
