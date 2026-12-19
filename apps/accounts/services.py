import csv
import io

from django.conf import settings
from django.contrib.auth import authenticate, login
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.audit.services import record as audit
from apps.core.changes import apply_changes
from apps.core.exceptions import ConflictError
from apps.core.permissions import require_admin
from apps.core.queueing import enqueue
from apps.institution.services import lock_active_department
from apps.notifications.services import notify, notify_admins

from . import tasks, throttling
from .emails import VERIFY_SALT
from .models import LoginAttempt, RosterEntry, StaffProfile, StudentProfile, User

Status = User.RegistrationStatus
PROFILE_FIELDS = ("department", "roll_number", "course", "branch", "year", "section", "mobile")
DUPLICATE = "An account with this email address or roll number already exists."
MAX_ROSTER_ROWS = 50_000
NO_EMAIL = "We cannot send emails right now. Try again in a few minutes."


class InvalidCredentials(Exception):
    def __init__(self):
        super().__init__(
            "Sign in failed. Check your email and password. "
            "New registrations can sign in only after approval."
        )


def sign_in(request, email, password):
    throttling.check_login(email)
    user = authenticate(request, username=email, password=password)
    if user is None:
        throttling.record(LoginAttempt.Kind.LOGIN, email)
        raise InvalidCredentials
    throttling.record(LoginAttempt.Kind.LOGIN, email, succeeded=True, user=user)
    login(request, user)
    return user


def request_password_reset(email):
    return _request_email(LoginAttempt.Kind.RESET, tasks.send_password_reset, email)


def request_verification(email):
    return _request_email(LoginAttempt.Kind.VERIFY, tasks.send_email_verification, email)


def _request_email(kind, task, email):
    """False only when emails cannot be sent at all, which is the same for every address."""
    if not throttling.email_allowed(kind, email):
        return True
    queued = enqueue(task, email)
    if queued:
        throttling.record(kind, email)
    return queued


def _email(user, event, log):
    """Record an email for someone who cannot read in-app notifications yet."""
    notify(user, event, log.pk, "", reverse("login"), email=True, in_app=False)


def user_for_verification(token):
    """The pending user a link belongs to, or None if it is forged, expired or out of date."""
    try:
        pk, email = signing.loads(
            token, salt=VERIFY_SALT, max_age=settings.EMAIL_VERIFICATION_TIMEOUT
        )
    except signing.BadSignature:
        return None
    return User.objects.filter(pk=pk, email=email, registration_status=Status.PENDING).first()


def verify_email(user, password):
    """Needs the mailbox and the password together.

    Otherwise someone could register with another person's address, wait for that person to
    click the link, and hold the password to an account approved in their name.
    """
    throttling.check_login(user.email)
    if not user.check_password(password):
        throttling.record(LoginAttempt.Kind.LOGIN, user.email)
        raise InvalidCredentials
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        if user.email_verified_at is None:
            user.email_verified_at = timezone.now()
            user.save()
            audit("student.email_verified", user, actor=user)
            # One per Admin per day, however many students register.
            notify_admins(
                "registrations_waiting",
                timezone.localdate().isoformat(),
                "New registrations are waiting for review",
                f"{reverse('students')}?status=pending&verified=yes&ordering=oldest",
            )


def register_student(*, email, password, full_name, **profile):
    """Create a Pending student and email a verification link.

    A registration that was rejected, or whose email was never verified, may be sent again.
    """
    throttling.check_registration()
    throttling.record(LoginAttempt.Kind.REGISTER, email)
    email = User.objects.normalize_email(email)
    try:
        with transaction.atomic():
            matches = list(
                User.objects.select_for_update(of=("self",)).filter(
                    Q(email=email) | Q(student_profile__roll_number=profile["roll_number"])
                )
            )
            if not matches:
                user = User.objects.create_user(email, password, full_name=full_name)
                StudentProfile.objects.create(user=user, **profile)
                _email(user, "verify_email", audit("student.registered", user))
                return user
            user = matches[0]
            replaceable = user.registration_status == Status.REJECTED or (
                user.registration_status == Status.PENDING and user.email_verified_at is None
            )
            if len(matches) > 1 or not replaceable:
                raise ConflictError(DUPLICATE)
            changes = _apply(user, {"email": email, "full_name": full_name, **profile})
            user.set_password(password)
            user.registration_status = Status.PENDING
            user.reviewed_by = user.reviewed_at = None
            user.rejection_reason = ""
            user.email_verified_at = None
            user.save()
            user.student_profile.save()
            log = audit("student.reregistered", user, changes=changes)
            _email(user, "verify_email", log)
            return user
    except IntegrityError:
        raise ConflictError(DUPLICATE) from None


def _apply(user, values, related="student_profile", related_fields=PROFILE_FIELDS):
    profile = {k: v for k, v in values.items() if k in related_fields}
    account = {k: v for k, v in values.items() if k not in related_fields}
    return apply_changes(user, account) | apply_changes(getattr(user, related), profile)


def _locked_student(student_id):
    return _locked(student_id, User.Role.STUDENT)


def _locked(pk, role):
    return User.objects.select_for_update().get(pk=pk, role=role)


@transaction.atomic
def approve_student(actor, student_id):
    require_admin(actor)
    user = _locked_student(student_id)
    if user.registration_status == Status.APPROVED:
        raise ConflictError("This registration is already approved.")
    if user.email_verified_at is None:
        raise ConflictError("The student has not verified their email address yet.")
    return _decide(actor, user, Status.APPROVED, "")


@transaction.atomic
def reject_student(actor, student_id, reason):
    require_admin(actor)
    user = _locked_student(student_id)
    if user.registration_status != Status.PENDING:
        raise ConflictError("Only a pending registration can be rejected.")
    return _decide(actor, user, Status.REJECTED, reason)


def _decide(actor, user, new_status, reason):
    changes = {"registration_status": [user.registration_status, new_status.value]}
    if reason:
        changes["reason"] = reason
    user.registration_status = new_status
    user.rejection_reason = reason
    user.reviewed_by = actor
    user.reviewed_at = timezone.now()
    user.save()
    log = audit(f"student.{new_status.value}", user, actor=actor, changes=changes)
    _email(user, "registration_decision", log)
    return user


def set_student_active(actor, student_id, active):
    return _set_active(actor, student_id, active, User.Role.STUDENT)


def set_staff_active(actor, staff_id, active):
    return _set_active(actor, staff_id, active, User.Role.STAFF)


@transaction.atomic
def _set_active(actor, pk, active, role):
    require_admin(actor)
    user = _locked(pk, role)
    if active and role == User.Role.STAFF:
        lock_active_department(user.staff_profile.department_id)
    if not active and role == User.Role.STAFF:
        _require_no_open_queries(user)
    if user.is_active == active:
        raise ConflictError(f"This account is already {'active' if active else 'deactivated'}.")
    user.is_active = active
    user.save()
    audit(
        f"{role.value}.{'activated' if active else 'deactivated'}",
        user,
        actor=actor,
        changes={"is_active": [not active, active]},
    )
    return user


def update_student(actor, student_id, values):
    require_admin(actor)
    try:
        with transaction.atomic():
            user = _locked_student(student_id)
            changes = _apply(user, values)
            if changes:
                verify_again = "email" in changes and user.registration_status != Status.APPROVED
                if verify_again:
                    user.email_verified_at = None
                user.save()
                user.student_profile.save()
                log = audit("student.updated", user, actor=actor, changes=changes)
                if verify_again:
                    _email(user, "verify_email", log)
            return user
    except IntegrityError:
        raise ConflictError(DUPLICATE) from None


@transaction.atomic
def update_own_mobile(user, mobile):
    profile = StudentProfile.objects.select_for_update().get(user=user)
    if profile.mobile != mobile:
        changes = {"mobile": [profile.mobile, mobile]}
        profile.mobile = mobile
        profile.save()
        audit("profile.updated", user, actor=user, changes=changes)
    return profile


def bulk_students(actor, ids, action, *, reason="", year=None, section=""):
    """Each row succeeds or fails on its own, and the caller gets a result per row."""
    require_admin(actor)
    values = {k: v for k, v in (("year", year), ("section", section)) if v}
    actions = {
        "approve": lambda pk: approve_student(actor, pk),
        "reject": lambda pk: reject_student(actor, pk, reason),
        "update": lambda pk: update_student(actor, pk, values),
    }
    results = []
    for pk in dict.fromkeys(ids):
        try:
            actions[action](pk)
            results.append({"id": pk, "ok": True, "message": ""})
        except ConflictError as exc:
            results.append({"id": pk, "ok": False, "message": str(exc)})
        except User.DoesNotExist:
            results.append({"id": pk, "ok": False, "message": "Student not found."})
    return results


def import_roster(actor, uploaded):
    """Read a CSV with roll_number and email columns. Any bad row stops the whole import."""
    require_admin(actor)
    rows = _read_roster(uploaded)
    now = timezone.now()
    with transaction.atomic():
        RosterEntry.objects.bulk_create(
            [RosterEntry(roll_number=r, email=e, updated_at=now) for r, e in rows.items()],
            batch_size=1000,
            update_conflicts=True,
            update_fields=["email", "updated_at"],
        )
        audit("roster.imported", actor, actor=actor, changes={"rows": len(rows)})
    return len(rows)


def _read_roster(uploaded):
    rows, problems = {}, []
    try:
        reader = csv.DictReader(io.StringIO(uploaded.read().decode("utf-8-sig")), strict=True)
        columns = {(name or "").strip().lower(): name for name in reader.fieldnames or []}
        if not {"roll_number", "email"} <= columns.keys():
            raise ValidationError("The first row must contain the columns roll_number and email.")
        for row in reader:
            roll = (row[columns["roll_number"]] or "").strip().upper()
            email = User.objects.normalize_email(row[columns["email"]])
            if not roll and not email:
                continue
            if not 0 < len(roll) <= 30 or roll in rows or not _is_email(email):
                problems.append(str(reader.line_num))
            rows[roll] = email
            if len(rows) > MAX_ROSTER_ROWS:
                raise ValidationError(f"The file has more than {MAX_ROSTER_ROWS:,} rows.")
    except (UnicodeDecodeError, csv.Error):
        raise ValidationError("This is not a readable UTF-8 CSV file.") from None
    if problems:
        raise ValidationError(
            "Nothing was imported. A roll number or email is missing, invalid or repeated. "
            f"Problem rows: {len(problems)}. First lines: {', '.join(problems[:10])}."
        )
    if not rows:
        raise ValidationError("The file has no students in it.")
    return rows


def _is_email(value):
    try:
        validate_email(value)
    except ValidationError:
        return False
    return len(value) <= 254


@transaction.atomic
def save_password(form, action):
    """Save a validated Django password form. Changing the hash ends other sessions."""
    user = form.save()
    audit(action, user, actor=user)
    return user


STAFF_FIELDS = ("department", "employee_code", "designation")
STAFF_DUPLICATE = "An account with this email address or employee code already exists."


def create_staff(actor, values):
    """Create an approved staff account with no password and email a link to choose one."""
    require_admin(actor)
    profile = {name: values[name] for name in STAFF_FIELDS}
    try:
        with transaction.atomic():
            lock_active_department(profile["department"].pk)
            user = User.objects.create_user(
                values["email"],
                None,
                full_name=values["full_name"],
                role=User.Role.STAFF,
                registration_status=Status.APPROVED,
                reviewed_by=actor,
                reviewed_at=timezone.now(),
            )
            StaffProfile.objects.create(user=user, **profile)
            _email(user, "staff_invitation", audit("staff.created", user, actor=actor))
            return user
    except IntegrityError:
        raise ConflictError(STAFF_DUPLICATE) from None


def _require_no_open_queries(user):
    count = user.staff_profile.queries.filter(resolved_at=None, closed_at=None).count()
    if count:
        raise ConflictError(
            f"{user.full_name} still has open queries: {count}. Reassign or forward them first."
        )


def update_staff(actor, staff_id, values):
    require_admin(actor)
    try:
        with transaction.atomic():
            user = _locked(staff_id, User.Role.STAFF)
            changes = _apply(user, values, "staff_profile", STAFF_FIELDS)
            if "department" in changes:
                _require_no_open_queries(user)
                lock_active_department(user.staff_profile.department_id)
            if changes:
                user.save()
                user.staff_profile.save()
                audit("staff.updated", user, actor=actor, changes=changes)
            return user
    except IntegrityError:
        raise ConflictError(STAFF_DUPLICATE) from None
