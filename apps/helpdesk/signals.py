"""Lets other apps react to a query without the workflow depending on them.

Both are sent inside the transaction that makes the change.
"""

from django.dispatch import Signal

query_submitted = Signal()  # query
query_classified = Signal()  # query, actor
