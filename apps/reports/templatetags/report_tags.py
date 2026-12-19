from django import template

register = template.Library()


@register.filter
def at(row, index):
    """The value in one column of a row."""
    return row[index]


@register.filter
def cells(row, columns):
    """Each value with the name of its column."""
    return list(zip(columns, row, strict=True))
