from django import forms

from apps.core.forms import StyledMixin

from .models import ChatMessage


class QuestionForm(StyledMixin, forms.Form):
    question = forms.CharField(
        label="Your question",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class RatingForm(StyledMixin, forms.Form):
    helpful = forms.ChoiceField(choices=[("yes", "Yes"), ("no", "No")])
    comment = forms.CharField(required=False, max_length=500)

    def values(self):
        values = self.cleaned_data
        return {"helpful": values["helpful"] == "yes", "comment": values["comment"]}


class AnswerFilterForm(StyledMixin, forms.Form):
    outcome = forms.ChoiceField(
        required=False,
        label="Result",
        choices=[("", "Any result"), *ChatMessage.Outcome.choices[1:]],
    )
    rating = forms.ChoiceField(
        required=False,
        choices=[("", "Any rating"), ("helpful", "Helpful"), ("not", "Not helpful")],
    )
    date_from = forms.DateField(
        required=False, label="From", widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        required=False, label="To", widget=forms.DateInput(attrs={"type": "date"})
    )
