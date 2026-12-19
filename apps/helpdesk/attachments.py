from django.core.exceptions import ValidationError

from apps.core.files import check_file, store

from .models import QueryAttachment

MAX_FILES = 5
MAX_MB = 5
ALLOWED = (".pdf", ".png", ".jpg", ".jpeg", ".docx")
ACCEPT = ",".join(ALLOWED)


def check_files(files):
    if len(files) > MAX_FILES:
        raise ValidationError(f"Attach at most {MAX_FILES} files.")
    for file in files:
        check_file(file, allowed=ALLOWED, max_mb=MAX_MB)


def store_files(stored, files, *, query, uploaded_by, message=None):
    for file in files:
        QueryAttachment.objects.create(
            query=query, message=message, uploaded_by=uploaded_by, **store(stored, file, "queries")
        )
