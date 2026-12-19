from django import forms

from apps.core.forms import StyledMixin
from apps.helpdesk.forms import text_area


class DraftForm(StyledMixin, forms.Form):
    text = forms.CharField(
        label="Suggested reply",
        max_length=5000,
        widget=text_area(8),
        help_text="Written by AI from the documents below. Check and edit it before you send it.",
    )


class SearchForm(StyledMixin, forms.Form):
    text = forms.CharField(label="What are you looking for?", min_length=3, max_length=500)
