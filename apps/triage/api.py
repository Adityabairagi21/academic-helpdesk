from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.assistant.api import source_data
from apps.assistant.selectors import mark_current
from apps.core.api import body, invalid
from apps.core.permissions import IsAdmin, has_role
from apps.helpdesk.models import HelpdeskQuery
from apps.helpdesk.selectors import visible_queries

from . import searching, selectors, services
from .forms import DraftForm, SearchForm
from .models import QueryResponseDraft


def draft_data(draft, reader):
    mark_current([draft], reader)
    return {
        "id": draft.pk,
        "status": draft.status,
        "generated_text": draft.generated_text,
        "text": draft.text,
        "message": draft.message_id,
        "created_at": draft.created_at,
        "sources": [source_data(source) for source in draft.sources.all()],
    }


class RoleView(APIView):
    roles = ()

    def check_permissions(self, request):
        super().check_permissions(request)
        if not has_role(request.user, *self.roles):
            self.permission_denied(request)

    def query(self, pk):
        return get_object_or_404(visible_queries(self.request.user), pk=pk)

    def draft(self, pk, draft_id):
        return get_object_or_404(selectors.drafts(self.request.user, self.query(pk)), pk=draft_id)

    def change(self, run, *args, **values):
        try:
            return run(self.request.user, *args, **values)
        except (HelpdeskQuery.DoesNotExist, QueryResponseDraft.DoesNotExist):
            raise Http404 from None


class Similar(RoleView):
    roles = ("staff", "admin")

    def get(self, request, pk):
        matches = selectors.similar_queries(request.user, self.query(pk))
        return Response(
            [
                {
                    "query_number": match.similar.query_number,
                    "id": match.similar_id if match.can_open else None,
                    "subject": match.similar.subject,
                    "status": match.similar.status,
                    "resolution": match.resolution or "",
                    "score": round(match.score, 3),
                }
                for match in matches
            ]
        )


class AnalysisRetry(RoleView):
    permission_classes = [IsAdmin]
    roles = ("admin",)

    def post(self, request, pk):
        item = self.change(services.retry_analysis, pk)
        return Response({"status": item.status}, status=status.HTTP_202_ACCEPTED)


class Drafts(RoleView):
    roles = ("staff",)

    def post(self, request, pk):
        draft = self.change(services.request_draft, pk)
        return Response(draft_data(draft, request.user), status=status.HTTP_202_ACCEPTED)


class Draft(RoleView):
    roles = ("staff",)

    def get(self, request, pk, draft_id):
        return Response(draft_data(self.draft(pk, draft_id), request.user))

    def patch(self, request, pk, draft_id):
        form = DraftForm(body(request))
        if not form.is_valid():
            return invalid(form)
        self.change(services.edit_draft, pk, draft_id, **form.cleaned_data)
        return self.get(request, pk, draft_id)


class PostDraft(RoleView):
    roles = ("staff",)

    def post(self, request, pk, draft_id):
        text = None
        if body(request).get("text") is not None:
            form = DraftForm(body(request))
            if not form.is_valid():
                return invalid(form)
            text = form.cleaned_data["text"]
        self.change(services.post_draft, pk, draft_id, text=text)
        return Response(draft_data(self.draft(pk, draft_id), request.user))


class Search(RoleView):
    roles = ("staff", "admin")

    def post(self, request):
        form = SearchForm(body(request))
        if not form.is_valid():
            return invalid(form)
        search = services.search_documents(request.user, form.cleaned_data["text"])
        return Response({"id": search.pk, "status": search.status}, status=status.HTTP_202_ACCEPTED)


class SearchResult(RoleView):
    roles = ("staff", "admin")

    def get(self, request, pk):
        search = get_object_or_404(selectors.my_searches(request.user), pk=pk)
        results = [
            {
                "document": item["chunk"].version.document_id,
                "title": item["chunk"].version.document.title,
                "section": item["chunk"].section,
                "pages": item["pages"],
                "excerpt": item["chunk"].content,
                "score": item["score"],
            }
            for item in searching.results(search, request.user)
        ]
        return Response({"id": search.pk, "status": search.status, "results": results})
