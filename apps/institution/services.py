from django.db import IntegrityError, transaction

from apps.audit.services import record as audit
from apps.core.changes import apply_changes
from apps.core.exceptions import ConflictError
from apps.core.permissions import require_admin

from .models import Department, QueryCategory, SystemSetting
from .system_settings import SETTINGS, get_settings


def lock_active_department(department_id):
    """Hold the department row so it cannot be deactivated while something joins it."""
    department = Department.objects.select_for_update().get(pk=department_id)
    if not department.is_active:
        raise ConflictError(f"{department.name} is deactivated. Activate it first.")
    return department


def create_record(actor, model, values):
    require_admin(actor)
    try:
        with transaction.atomic():
            record = model(**values)
            _check(record, values)
            record.save()
            audit(f"{model._meta.model_name}.created", record, actor=actor)
            return record
    except IntegrityError:
        raise _duplicate(model) from None


def update_record(actor, model, pk, values):
    require_admin(actor)
    try:
        with transaction.atomic():
            record = model.objects.select_for_update().get(pk=pk)
            changes = apply_changes(record, values)
            if changes:
                _check(record, changes)
                record.save()
                audit(f"{model._meta.model_name}.updated", record, actor=actor, changes=changes)
            return record
    except IntegrityError:
        raise _duplicate(model) from None


def _duplicate(model):
    return ConflictError(f"Another {model._meta.verbose_name} already uses this name or code.")


def _check(record, changed):
    """Rules that span tables. `changed` holds the names of the fields being set."""
    if isinstance(record, QueryCategory):
        joins = "department" in changed or ("is_active" in changed and record.is_active)
        if record.is_active and record.department_id and joins:
            lock_active_department(record.department_id)
    if isinstance(record, Department) and record.pk and "is_active" in changed:
        if not record.is_active:
            _check_department_is_unused(record)


def _check_department_is_unused(department):
    staff = department.staff.filter(user__is_active=True).count()
    categories = department.categories.filter(is_active=True).count()
    queries = department.queries.filter(resolved_at=None, closed_at=None).count()
    if queries:
        raise ConflictError(
            f"{department.name} still has open queries: {queries}. Finish or forward them first."
        )
    if staff or categories:
        raise ConflictError(
            f"{department.name} still has {staff} active staff and {categories} active "
            "categories. Move or deactivate them first."
        )


@transaction.atomic
def update_settings(actor, values):
    require_admin(actor)
    current = get_settings()
    for key, value in values.items():
        if current[key] == value:
            continue
        row, _ = SystemSetting.objects.update_or_create(
            setting_key=key,
            defaults={
                "value": value,
                "value_type": SETTINGS[key].value_type,
                "updated_by": actor,
            },
        )
        audit("setting.updated", row, actor=actor, changes={key: [current[key], value]})
    return get_settings()
