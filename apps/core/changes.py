def plain(value):
    return value if isinstance(value, int | str | None) else str(value)


def apply_changes(target, values):
    """Set changed values on a model instance, returning {field: [old, new]} for the audit row."""
    changes = {}
    for field, new in values.items():
        old = getattr(target, field)
        if old != new:
            setattr(target, field, new)
            changes[field] = [plain(old), plain(new)]
    return changes
