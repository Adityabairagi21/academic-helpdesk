"""One description per Admin-managed table, shared by the pages and the API."""

from collections.abc import Callable
from dataclasses import dataclass

from django.db.models import Q

from apps.core.permissions import has_role

from .forms import CategoryForm, DepartmentForm, FaqForm
from .models import Department, Faq, QueryCategory


@dataclass(frozen=True)
class Kind:
    slug: str
    model: type
    form: type
    title: str
    singular: str
    search: tuple
    columns: tuple
    serialize: Callable
    related: tuple = ()
    # Extra condition for people who are not Admins, on top of the row being active.
    visible: Q = Q()


def department_ref(department):
    return {"id": department.pk, "name": department.name} if department else None


KINDS = {
    kind.slug: kind
    for kind in (
        Kind(
            slug="departments",
            model=Department,
            form=DepartmentForm,
            title="Departments",
            singular="department",
            search=("name", "code"),
            columns=(("Name", "name"), ("Code", "code")),
            serialize=lambda d: {"id": d.pk, "name": d.name, "code": d.code},
        ),
        Kind(
            slug="categories",
            model=QueryCategory,
            form=CategoryForm,
            title="Query categories",
            singular="category",
            search=("name", "department__name"),
            columns=(("Name", "name"), ("Department", "department")),
            serialize=lambda c: {
                "id": c.pk,
                "name": c.name,
                "department": department_ref(c.department),
            },
            related=("department",),
        ),
        Kind(
            slug="faqs",
            model=Faq,
            form=FaqForm,
            title="Manage FAQs",
            singular="FAQ",
            search=("question", "answer", "keywords"),
            columns=(("Question", "question"), ("Category", "category")),
            serialize=lambda f: {
                "id": f.pk,
                "question": f.question,
                "answer": f.answer,
                "keywords": f.keywords,
                "category": {"id": f.category_id, "name": f.category.name},
            },
            related=("category",),
            visible=Q(category__is_active=True),
        ),
    )
}


def list_records(actor, kind, *, search="", active="", category=None):
    """Admins see everything; everyone else sees active rows only."""
    found = kind.model.objects.select_related(*kind.related)
    if not has_role(actor, "admin"):
        found = found.filter(kind.visible, is_active=True)
    elif active in ("yes", "no"):
        found = found.filter(is_active=active == "yes")
    for word in search.split()[:10]:
        match = Q()
        for field in kind.search:
            match |= Q(**{f"{field}__icontains": word})
        found = found.filter(match)
    if category and kind.model is Faq:
        found = found.filter(category=category)
    return found
