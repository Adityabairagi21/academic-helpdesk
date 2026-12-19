from urllib.parse import urlencode

PAGE_SIZE = 50


def filter_query(request):
    """The current filters as a query string, without empty values or the page number."""
    return urlencode({k: v for k, v in request.GET.items() if v and k != "page"})
