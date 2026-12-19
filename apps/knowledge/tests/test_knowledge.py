import hashlib
import io
import json
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.accounts import services as accounts
from apps.audit.models import AuditLog
from apps.conftest import JSON
from apps.core.exceptions import ConflictError
from apps.institution.models import Department
from apps.knowledge import index, pipeline, selectors, services, tasks
from apps.knowledge.models import (
    DocumentChunk,
    DocumentProcessingJob,
    DocumentVersion,
    KnowledgeDocument,
)
from apps.notifications.models import Notification

pytestmark = pytest.mark.django_db
RULES = "Attendance\n\nStudents need {} percent attendance to sit the examination."
SEVENTY_FIVE = RULES.format(75)


class FakeEmbedder:
    key = "fake"

    def __init__(self):
        self.calls = 0

    def count_tokens(self, text):
        return len(text.split())

    def embed(self, texts):
        self.calls += len(texts)
        return [hashlib.sha256(text.encode()).hexdigest() for text in texts]


class FakeStore:
    """A vector is the hash of its text, so only the same text is similar."""

    def __init__(self):
        self.rows, self.down = {}, False

    def _check(self):
        if self.down:
            raise ConnectionError

    def version_ids(self, version_id):
        self._check()
        return {key for key, (owner, _) in self.rows.items() if owner == version_id}

    def upsert(self, version_id, ids, vectors):
        self._check()
        self.rows |= {key: (version_id, v) for key, v in zip(ids, vectors, strict=True)}

    def query(self, vector, limit, version_ids):
        self._check()
        owned = [(k, v) for k, (owner, v) in self.rows.items() if owner in version_ids]
        return sorted(((k, float(v == vector)) for k, v in owned), key=lambda x: -x[1])[:limit]

    def delete(self, ids):
        self._check()
        for key in ids:
            del self.rows[key]

    def delete_version(self, version_id):
        self.delete(self.version_ids(version_id))


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture(autouse=True)
def vectors(monkeypatch):
    store, embedder = FakeStore(), FakeEmbedder()
    monkeypatch.setattr(index, "store", lambda: store)
    monkeypatch.setattr(index, "embedder", lambda: embedder)
    monkeypatch.setattr(index, "reset", lambda: None)
    store.embedder = embedder
    return store


def text_file(text, name="rules.txt"):
    return SimpleUploadedFile(name, text.encode())


def days(number):
    return timezone.localdate() + timedelta(days=number)


@pytest.fixture
def upload(admin):
    def make(text=SEVENTY_FIVE, audience="all", departments=(), start=0, end=None, **details):
        return services.create_document(
            admin,
            title=details.pop("title", "Rules"),
            file=text_file(text),
            effective_from=days(start),
            effective_to=end and days(end),
            audience=audience,
            departments=departments,
            **details,
        )

    return make


@pytest.fixture
def live(upload):
    document = upload()
    tasks.process_due()
    document.refresh_from_db()
    assert document.current_version.version_no == 1
    return document


def replace(admin, document, text, start=0):
    version = services.add_version(
        admin, document.pk, file=text_file(text), effective_from=days(start), effective_to=None
    )
    document.refresh_from_db()
    return version


def found_by(user):
    return " ".join(selectors.usable_chunks(user).values_list("content", flat=True))


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def statuses(document):
    return dict(document.versions.values_list("version_no", "status"))


# Replacement


def test_old_text_serves_until_the_new_version_is_ready_then_never_again(
    admin, make_student, live, vectors
):
    student = make_student()
    old_rows = set(vectors.rows)
    replace(admin, live, RULES.format(80))
    assert "75 percent" in found_by(student)
    tasks.process_due()
    text = found_by(student)
    assert "80 percent" in text and "75" not in text
    assert statuses(live) == {1: "superseded", 2: "indexed"}
    assert not old_rows & set(vectors.rows)
    assert DocumentChunk.objects.filter(version__version_no=1).exists()


def test_failed_replacement_leaves_the_old_version_serving(admin, make_student, live):
    replace(admin, live, "   ")
    tasks.process_due()
    assert statuses(live) == {1: "indexed", 2: "failed"}
    assert "75 percent" in found_by(make_student())
    assert Notification.objects.get(event="document_failed").recipient == admin


def test_old_vectors_that_cannot_be_deleted_are_never_usable(
    admin, make_student, live, vectors, monkeypatch
):
    def fail(version_id):
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr(vectors, "delete_version", fail)
        replace(admin, live, RULES.format(80))
        tasks.process_due()
    assert len(vectors.version_ids(live.versions.get(version_no=1).pk)) > 0
    assert "75" not in found_by(make_student())
    tasks.sweep()
    assert not vectors.version_ids(live.versions.get(version_no=1).pk)


def test_an_older_upload_finishing_late_does_not_replace_a_newer_one(admin, live):
    replace(admin, live, RULES.format(80))
    replace(admin, live, RULES.format(85))
    jobs = DocumentProcessingJob.objects.filter(status="queued")
    late = jobs.get(version__version_no=2)
    DocumentProcessingJob.objects.filter(pk=late.pk).update(
        next_at=timezone.now() + timedelta(days=2)
    )
    pipeline.run(pipeline.claim())
    live.refresh_from_db()
    assert live.current_version.version_no == 3
    assert statuses(live) == {1: "superseded", 2: "superseded", 3: "indexed"}
    DocumentProcessingJob.objects.filter(pk=late.pk).update(next_at=timezone.now())
    assert pipeline.claim() is None
    late.refresh_from_db()
    assert late.status == "cancelled"


def test_future_version_waits_for_its_date(admin, make_student, live):
    student = make_student()
    version = replace(admin, live, RULES.format(80), start=3)
    tasks.process_due()
    tasks.sweep()
    assert "75 percent" in found_by(student)
    version.refresh_from_db()
    assert version.state.startswith("Starts on")
    DocumentVersion.objects.filter(pk=version.pk).update(effective_from=days(0))
    tasks.sweep()
    assert "80 percent" in found_by(student) and "75" not in found_by(student)


def test_expired_document_is_not_used(make_student, upload):
    document = upload(start=-10, end=-1)
    tasks.process_due()
    student = make_student()
    assert found_by(student) == ""
    document.refresh_from_db()
    assert document.state == "Expired"
    assert client_for(student).get(f"/documents/{document.pk}/download").status_code == 404


# Who can read


@pytest.mark.parametrize(
    ("audience", "own", "readers"),
    [
        ("all", False, {"student", "other student", "staff", "other staff"}),
        ("students", False, {"student", "other student"}),
        ("staff", True, {"staff"}),
        ("students", True, {"student"}),
        ("all", True, {"student", "staff"}),
        ("", False, set()),
    ],
)
def test_only_the_chosen_readers_find_list_or_download(
    admin, make_student, department, upload, audience, own, readers
):
    other = Department.objects.create(code="OTH", name="Other")

    def staff(number, where):
        values = {
            "full_name": "Officer",
            "email": f"o{number}@example.test",
            "department": where,
            "employee_code": f"E{number}",
            "designation": "Clerk",
        }
        return accounts.create_staff(admin, values)

    people = {
        "student": make_student(1),
        "other student": make_student(2),
        "staff": staff(1, department),
        "other staff": staff(2, other),
    }
    people["other student"].student_profile.department = other
    people["other student"].student_profile.save()
    document = upload(audience=audience, departments=[department] if own else [])
    tasks.process_due()
    for name, person in people.items():
        allowed, client = name in readers, client_for(person)
        assert ("75 percent" in found_by(person)) == allowed
        assert (client.get(f"/api/v1/documents/{document.pk}").status_code == 200) == allowed
        assert client.get("/api/v1/documents").json()["count"] == int(allowed)
        assert ("Rules" in client.get("/documents").content.decode()) == allowed
        for url in ("/documents/{}/download", "/api/v1/documents/{}/download"):
            got = client.get(url.format(document.pk)).status_code
            assert got == (200 if allowed else 404)
    assert "75 percent" in found_by(admin)


def test_changes_to_access_and_visibility_work_at_once(admin, make_student, live):
    student = make_student()
    assert found_by(student)
    services.set_access(admin, live.pk, audience="staff", departments=[])
    assert found_by(student) == ""
    services.set_access(admin, live.pk, audience="all", departments=[])
    services.update_document(admin, live.pk, {"is_active": False})
    assert found_by(student) == ""
    assert AuditLog.objects.get(
        action="document.access_changed", changes__access__1__startswith="staff"
    )


def test_old_versions_are_for_admins_only(admin, make_student, live):
    replace(admin, live, RULES.format(80))
    tasks.process_due()
    url = f"/documents/{live.pk}/download"
    student, boss = client_for(make_student()), client_for(admin)
    assert b"80" in b"".join(student.get(url).streaming_content)
    assert student.get(f"{url}?version=1").status_code == 404
    old = boss.get(f"{url}?version=1")
    assert b"75" in b"".join(old.streaming_content)
    assert old["Content-Disposition"].startswith("attachment")
    assert boss.get(f"{url}?version=x").status_code == 404


def test_only_admins_manage(make_student, live):
    student = make_student()
    client = client_for(student)
    base, page = f"/api/v1/documents/{live.pk}", f"/manage/documents/{live.pk}"
    for url in ("/manage/documents", "/manage/documents/new", page):
        assert client.get(url).status_code == 403
    for url in (f"{page}/active", f"{page}/remove", f"{page}/versions/1/discard"):
        assert client.post(url).status_code == 403
    assert client.post("/api/v1/documents").status_code == 403
    assert client.patch(base, {}, JSON).status_code == 403
    assert client.put(f"{base}/access-policies", {}, JSON).status_code == 403
    assert client.get(f"{base}/versions").status_code == 403
    assert client.post(f"{base}/versions/1/confirm").status_code == 403
    assert client.delete(f"{base}/index").status_code == 403
    with pytest.raises(PermissionDenied):
        services.remove_from_search(student, live.pk)
    assert Client().get("/documents").status_code == 302
    assert Client().get(base).status_code == 401


# Review


def test_personal_data_waits_for_an_admin(admin, make_student, upload, vectors):
    for number in range(1, 5):
        make_student(number)
    document = upload("Seating: CSE-001, CSE-002, CSE-003.")
    tasks.process_due()
    version = document.versions.get()
    assert version.status == "needs_review"
    assert "3 registered students" in version.warnings[0]
    assert not vectors.rows
    assert Notification.objects.get(event="document_review").recipient == admin
    assert "Check this file" in (
        client_for(admin).get(f"/manage/documents/{document.pk}").content.decode()
    )
    services.confirm_version(admin, document.pk, 1)
    tasks.process_due()
    version.refresh_from_db()
    assert (version.status, version.confirmed_by) == ("indexed", admin)
    assert AuditLog.objects.filter(action="document.version_confirmed").exists()
    with pytest.raises(ConflictError):
        services.confirm_version(admin, document.pk, 1)


def test_discarded_version_never_goes_live(admin, live):
    replace(admin, live, RULES.format(80))
    services.discard_version(admin, live.pk, 2)
    tasks.process_due()
    assert statuses(live) == {1: "indexed", 2: "removed"}
    with pytest.raises(ConflictError):
        services.discard_version(admin, live.pk, 1)


# Failures and repeats


def test_outage_is_retried_and_continues_where_it_stopped(live, admin, vectors, monkeypatch):
    monkeypatch.setattr(pipeline, "EMBED_BATCH", 1)
    long = "\n\n".join(f"Heading {n} " + "word " * 400 for n in range(4))
    replace(admin, live, long)
    real, before = vectors.upsert, vectors.embedder.calls

    def fail_on_third(version_id, ids, values):
        if len(vectors.version_ids(version_id)) == 2:
            raise ConnectionError
        real(version_id, ids, values)

    with monkeypatch.context() as patch:
        patch.setattr(vectors, "upsert", fail_on_third)
        tasks.process_due()
    job = DocumentProcessingJob.objects.first()
    assert (job.status, job.attempt) == ("queued", 1)
    assert job.next_at > timezone.now()
    tasks.sweep()
    assert statuses(live)[2] == "processing"
    DocumentProcessingJob.objects.filter(pk=job.pk).update(next_at=timezone.now())
    tasks.sweep()
    assert statuses(live)[2] == "indexed"
    # Four chunks, the third one twice, and one look-up to verify.
    assert vectors.embedder.calls - before == 6


def test_gives_up_after_the_last_attempt_and_can_start_again(upload, admin, vectors):
    document = upload()
    vectors.down = True
    for _ in range(len(pipeline.RETRY_MINUTES) + 1):
        DocumentProcessingJob.objects.update(next_at=timezone.now())
        tasks.process_due()
    assert statuses(document) == {1: "failed"}
    vectors.down = False
    services.reprocess_version(admin, document.pk, 1)
    tasks.process_due()
    assert statuses(document) == {1: "indexed"}


def test_worker_that_disappears_every_time_is_given_up(upload):
    document = upload()
    for _ in range(len(pipeline.RETRY_MINUTES) + 1):
        assert pipeline.claim()
        assert pipeline.claim() is None
        DocumentProcessingJob.objects.update(next_at=timezone.now())
    assert pipeline.claim() is None
    assert statuses(document) == {1: "failed"}
    assert "stopped several times" in DocumentProcessingJob.objects.get().error


def test_worker_that_lost_its_job_changes_nothing(upload):
    document = upload()
    first = pipeline.claim()
    DocumentProcessingJob.objects.update(next_at=timezone.now())
    second = pipeline.claim()
    pipeline.run(first)
    assert statuses(document) == {1: "processing"}
    pipeline.run(second)
    assert statuses(document) == {1: "indexed"}


def test_removal_while_processing_wins(admin, upload, vectors, monkeypatch):
    document = upload()
    real = vectors.upsert

    def remove_first(*args):
        services.remove_from_search(admin, document.pk)
        real(*args)

    monkeypatch.setattr(vectors, "upsert", remove_first)
    tasks.process_due()
    document.refresh_from_db()
    assert document.current_version is None
    assert statuses(document) == {1: "removed"}
    assert not vectors.rows


def test_vectors_that_cannot_be_found_again_stop_publication(upload, vectors, monkeypatch):
    document = upload()
    monkeypatch.setattr(vectors, "query", lambda *args: [])
    tasks.process_due()
    document.refresh_from_db()
    assert document.current_version is None


def test_remove_and_restore(admin, make_student, live, vectors):
    student = make_student()
    services.remove_from_search(admin, live.pk)
    assert found_by(student) == ""
    tasks.process_due()
    assert not vectors.rows
    assert DocumentChunk.objects.exists()
    with pytest.raises(ConflictError):
        services.remove_from_search(admin, live.pk)
    services.reprocess_version(admin, live.pk, 1)
    tasks.process_due()
    assert "75 percent" in found_by(student)


def test_rebuild_after_losing_the_vector_store(live, vectors, capsys):
    before = dict(vectors.rows)
    chunk = DocumentChunk.objects.get()
    vectors.rows.clear()
    call_command("rebuild_index")
    assert vectors.rows == before
    assert DocumentChunk.objects.get().pk == chunk.pk
    vectors.down = True
    with pytest.raises(SystemExit):
        call_command("rebuild_index")


def test_changed_splitting_updates_rows_and_clears_old_vectors(live, vectors, monkeypatch):
    real = pipeline.chunk_blocks
    monkeypatch.setattr(pipeline, "chunk_blocks", lambda b, c: real(b, c, target=4, overlap=0))
    call_command("rebuild_index")
    ids = set(DocumentChunk.objects.values_list("vector_id", flat=True))
    assert len(ids) > 1
    assert ids == set(vectors.rows)
    monkeypatch.undo()


def test_very_long_document_is_refused(upload, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_CHUNKS", 1)
    document = upload("word " * 2000)
    tasks.process_due()
    assert statuses(document) == {1: "failed"}
    assert "too long" in DocumentProcessingJob.objects.get().error


# Uploading


def post(client, file, **values):
    data = {"title": "Rules", "audience": "all", "file": file, **values}
    return client.post("/api/v1/documents", data)


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("a.pdf", b"plain text"),
        ("a.txt", b"bin\x00ary"),
        ("a.txt", "fée".encode("latin-1")),
        ("a.docx", b"PK\x03\x04 broken"),
        ("a.exe", b"MZ"),
        ("a.png", b"\x89PNG\r\n\x1a\n"),
        ("a.txt", b""),
        ("a.txt", b"x" * (25 * 1024 * 1024 + 1)),
    ],
    ids=["not-pdf", "binary", "encoding", "not-docx", "exe", "image", "empty", "too-large"],
)
def test_bad_files_are_refused(admin_client_, name, content):
    got = post(admin_client_, SimpleUploadedFile(name, content))
    assert got.status_code == 400
    assert "file" in got.json()["error"]["fields"]
    assert not KnowledgeDocument.objects.exists()


def test_same_file_twice_is_refused_and_leaves_no_file(admin_client_, live, settings):
    got = post(admin_client_, text_file(RULES.format(75)))
    assert got.status_code == 409
    assert "version 1" in got.json()["error"]["message"]
    stored = [path for path in settings.MEDIA_ROOT.rglob("*") if path.is_file()]
    assert len(stored) == 1
    assert KnowledgeDocument.objects.count() == 1


def test_failed_save_removes_the_stored_file(admin, upload, monkeypatch, settings):
    def fail(version):
        raise RuntimeError

    monkeypatch.setattr(services, "_queue", fail)
    with pytest.raises(RuntimeError):
        upload()
    assert not [path for path in settings.MEDIA_ROOT.rglob("*") if path.is_file()]


def test_dates_must_be_in_order(admin_client_):
    got = post(
        admin_client_, text_file("x"), effective_from="2026-02-01", effective_to="2026-01-01"
    )
    assert "effective_to" in got.json()["error"]["fields"]


def test_upload_survives_a_queue_outage(
    admin_client_, queue_is_down, monkeypatch, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        assert post(admin_client_, text_file(RULES.format(75))).status_code == 202
    assert DocumentProcessingJob.objects.get().status == "queued"


def test_api_round_trip(admin_client_, department, make_student):
    got = post(admin_client_, text_file(RULES.format(75)), departments=[department.pk])
    assert got.status_code == 202
    pk = got.json()["id"]
    assert got.json()["audience_departments"] == [department.pk]
    tasks.process_due()
    base = f"/api/v1/documents/{pk}"
    versions = admin_client_.get(f"{base}/versions").json()["results"]
    assert versions[0]["is_current"] and versions[0]["chunks"] == 1
    assert admin_client_.patch(base, {"title": "New"}, JSON).json()["title"] == "New"
    assert admin_client_.patch(base, {"current_version": 1}, JSON).status_code == 400
    assert admin_client_.put(f"{base}/access-policies", {}, JSON).status_code == 400
    sent = {"audience": "staff", "departments": []}
    access = admin_client_.put(f"{base}/access-policies", sent, JSON).json()
    assert (access["audience"], access["audience_departments"]) == ("staff", [])
    more = admin_client_.post(f"{base}/versions", {"file": text_file(RULES.format(80))})
    assert more.status_code == 202
    tasks.process_due()
    assert admin_client_.get(base).json()["version"] == 2
    assert admin_client_.post(f"{base}/versions/1/reprocess").status_code == 409
    assert admin_client_.post(f"{base}/versions/9/confirm").status_code == 404
    assert admin_client_.delete(f"{base}/index").status_code == 204
    student = client_for(make_student())
    assert student.get(base).status_code == 404


def test_pages(admin_client_, department, live):
    page = f"/manage/documents/{live.pk}"
    data = {
        "title": "<b>Fees</b>",
        "audience": "students",
        "departments": [department.pk],
        "file": text_file("Fees are due in July."),
    }
    done = admin_client_.post("/manage/documents/new", data)
    assert done.status_code == 302
    assert "&lt;b&gt;Fees" in admin_client_.get("/manage/documents").content.decode()
    assert "&lt;b&gt;Fees" in admin_client_.get(done.headers["Location"]).content.decode()
    data = {"form": "access", "audience": "", "departments": []}
    assert admin_client_.post(page, data).status_code == 302
    assert not live.policies.exists()
    data = {"form": "details", "title": "", "category": ""}
    assert admin_client_.post(page, data).status_code == 400
    data = {"form": "version", "file": text_file(RULES.format(75))}
    assert admin_client_.post(page, data).status_code == 409
    assert admin_client_.post(page, {"form": "x"}).status_code == 404
    admin_client_.post(f"{page}/active", {"active": "no"})
    live.refresh_from_db()
    assert not live.is_active
    admin_client_.post(f"{page}/remove")
    assert "already removed" in (admin_client_.post(f"{page}/remove", follow=True).content.decode())


def test_keyword_index_exists():
    with connection.cursor() as cursor:
        cursor.execute("SHOW INDEX FROM document_chunks WHERE Index_type = 'FULLTEXT'")
        assert cursor.fetchone()


def test_stored_file_is_private_and_unchanged(live):
    version = live.current_version
    assert "rules" not in version.storage_key
    with default_storage.open(version.storage_key) as file:
        assert hashlib.file_digest(io.BytesIO(file.read()), "sha256").hexdigest() == (
            version.checksum_sha256
        )
    assert json.dumps(version.warnings) == "[]"
