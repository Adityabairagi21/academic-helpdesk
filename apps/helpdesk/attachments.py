"""Checks and private storage for uploaded files.

A file's type is decided by its content, never by the name or type the browser sends. These
checks are not a virus scan, so files are only ever served as downloads.
"""

import hashlib
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import PurePosixPath, PureWindowsPath

from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.utils import timezone

from .models import QueryAttachment

MAX_FILES = 5
MAX_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
ACCEPT = ".pdf,.png,.jpg,.jpeg,.docx"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _tail(file, size):
    file.seek(max(file.size - size, 0))
    return file.read(size)


def _is_pdf(file, head):
    return head.startswith(b"%PDF-") and b"%%EOF" in _tail(file, 2048)


def _is_png(file, head):
    return head.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in _tail(file, 64)


def _is_jpeg(file, head):
    return head.startswith(b"\xff\xd8\xff") and b"\xff\xd9" in _tail(file, 65536)


def _is_docx(file, head):
    if not head.startswith(b"PK\x03\x04"):
        return False
    try:
        file.seek(0)
        with zipfile.ZipFile(file) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            return (
                {"[Content_Types].xml", "word/document.xml"} <= names
                and not any(name.lower().endswith("vbaproject.bin") for name in names)
                and len(entries) <= MAX_ZIP_ENTRIES
                and sum(entry.file_size for entry in entries) <= MAX_UNPACKED_BYTES
            )
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError):
        return False


TYPES = {
    ".pdf": ("application/pdf", _is_pdf),
    ".png": ("image/png", _is_png),
    ".jpg": ("image/jpeg", _is_jpeg),
    ".jpeg": ("image/jpeg", _is_jpeg),
    ".docx": (DOCX, _is_docx),
}


def clean_name(name):
    name = PurePosixPath(PureWindowsPath(name).name).name
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"/\\|?*').strip(" .")
    path = PurePosixPath(name or "file")
    return path.stem[: 150 - len(path.suffix)] + path.suffix


def check_files(files):
    if len(files) > MAX_FILES:
        raise ValidationError(f"Attach at most {MAX_FILES} files.")
    for file in files:
        name = clean_name(file.name)
        if file.size > MAX_BYTES:
            raise ValidationError(f"{name} is larger than 5 MB.")
        _, matches = TYPES.get(PurePosixPath(name).suffix.lower(), (None, None))
        if matches is None:
            raise ValidationError(f"{name} is not a PDF, PNG, JPG or DOCX file.")
        file.seek(0)
        head = file.read(16)
        valid = matches(file, head)
        file.seek(0)
        if not valid:
            raise ValidationError(f"{name} is damaged or is not the type its name says.")


@contextmanager
def removed_on_error():
    """Wrap this around the transaction, so a rollback also removes the files it stored."""
    stored = []
    try:
        yield stored
    except BaseException:
        for key in stored:
            default_storage.delete(key)
        raise


def store_files(stored, files, *, query, uploaded_by, message=None):
    for file in files:
        name = clean_name(file.name)
        file.seek(0)
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
        file.seek(0)
        key = default_storage.save(f"queries/{timezone.now():%Y/%m}/{uuid.uuid4().hex}", file)
        stored.append(key)
        QueryAttachment.objects.create(
            query=query,
            message=message,
            uploaded_by=uploaded_by,
            original_name=name,
            storage_key=key,
            content_type=TYPES[PurePosixPath(name).suffix.lower()][0],
            size=file.size,
            checksum_sha256=checksum,
        )
