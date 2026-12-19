"""Checks and private storage for uploaded files.

A file's type is decided by its content, never by the name or type the browser sends. These
checks are not a virus scan, so files are only ever served as downloads.
"""

import codecs
import hashlib
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import PurePosixPath, PureWindowsPath

from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.utils import timezone

MAX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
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


def _is_text(file, head):
    decoder = codecs.getincrementaldecoder("utf-8")()
    file.seek(0)
    try:
        while part := file.read(65536):
            if b"\x00" in part:
                return False
            decoder.decode(part)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    return True


TYPES = {
    ".pdf": ("application/pdf", _is_pdf),
    ".png": ("image/png", _is_png),
    ".jpg": ("image/jpeg", _is_jpeg),
    ".jpeg": ("image/jpeg", _is_jpeg),
    ".docx": (DOCX, _is_docx),
    ".txt": ("text/plain; charset=utf-8", _is_text),
}


def suffix_of(name):
    return PurePosixPath(name).suffix.lower()


def clean_name(name):
    name = PurePosixPath(PureWindowsPath(name).name).name
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"/\\|?*').strip(" .")
    path = PurePosixPath(name or "file")
    return path.stem[: 150 - len(path.suffix)] + path.suffix


def check_file(file, *, allowed, max_mb):
    """`allowed` lists suffixes, for example (".pdf", ".docx")."""
    name = clean_name(file.name)
    if file.size > max_mb * 1024 * 1024:
        raise ValidationError(f"{name} is larger than {max_mb} MB.")
    suffix = suffix_of(name)
    if suffix not in allowed:
        kinds = [kind[1:].upper() for kind in allowed if kind != ".jpeg"]
        raise ValidationError(f"{name} is not a {', '.join(kinds[:-1])} or {kinds[-1]} file.")
    file.seek(0)
    head = file.read(16)
    valid = TYPES[suffix][1](file, head)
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


def sha256(file):
    file.seek(0)
    digest = hashlib.file_digest(file, "sha256").hexdigest()
    file.seek(0)
    return digest


def store(stored, file, folder):
    """Save the file privately and return the fields every file record has."""
    name, checksum = clean_name(file.name), sha256(file)
    key = default_storage.save(f"{folder}/{timezone.now():%Y/%m}/{uuid.uuid4().hex}", file)
    stored.append(key)
    return {
        "original_name": name,
        "storage_key": key,
        "content_type": TYPES[suffix_of(name)][0],
        "size": file.size,
        "checksum_sha256": checksum,
    }


def download(record):
    try:
        file = default_storage.open(record.storage_key)
    except FileNotFoundError:
        raise Http404 from None
    return FileResponse(
        file,
        as_attachment=True,
        filename=record.original_name,
        content_type=record.content_type,
    )
