"""Each action's form and workflow function, shared by the pages and the API."""

from . import forms, workflow

ACTIONS = {
    "reply": (forms.ReplyForm, workflow.reply),
    "start": (forms.ActionForm, workflow.start),
    "request-information": (forms.MessageForm, workflow.request_information),
    "resolve": (forms.MessageForm, workflow.resolve),
    "forward": (forms.ForwardForm, workflow.forward),
    "assign": (forms.AssignForm, workflow.assign),
    "close": (forms.CloseForm, workflow.close),
    "reopen": (forms.ReopenForm, workflow.reopen),
    "classify": (forms.ClassifyForm, workflow.classify),
    "feedback": (forms.FeedbackForm, workflow.give_feedback),
}
