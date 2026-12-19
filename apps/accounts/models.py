from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q


class UserManager(BaseUserManager):
    @classmethod
    def normalize_email(cls, email):
        return (email or "").strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize_email(email))

    def create_user(self, email, password=None, **fields):
        email = self.normalize_email(email)
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email, **fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **fields):
        fields["role"] = User.Role.ADMIN
        fields["registration_status"] = User.RegistrationStatus.APPROVED
        return self.create_user(email, password, **fields)


class User(AbstractBaseUser):
    class Role(models.TextChoices):
        STUDENT = "student", "Student"
        STAFF = "staff", "Staff"
        ADMIN = "admin", "Admin"

    class RegistrationStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=10, choices=Role, default=Role.STUDENT)
    registration_status = models.CharField(
        max_length=10, choices=RegistrationStatus, default=RegistrationStatus.PENDING
    )
    email_verified_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    reviewed_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "users"
        constraints = [
            models.CheckConstraint(
                name="users_role_valid", condition=Q(role__in=["student", "staff", "admin"])
            ),
            models.CheckConstraint(
                name="users_registration_status_valid",
                condition=Q(registration_status__in=["pending", "approved", "rejected"]),
            ),
        ]
        indexes = [
            models.Index(
                fields=["role", "registration_status", "created_at"], name="users_review_idx"
            )
        ]

    def __str__(self):
        return self.email

    def clean(self):
        super().clean()
        self.email = type(self).objects.normalize_email(self.email)

    @property
    def can_sign_in(self):
        return self.is_active and self.registration_status == self.RegistrationStatus.APPROVED


class StudentProfile(models.Model):
    MAX_YEAR = 6

    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name="student_profile")
    department = models.ForeignKey(
        "institution.Department", on_delete=models.PROTECT, related_name="students"
    )
    roll_number = models.CharField(max_length=30, unique=True)
    course = models.CharField(max_length=100)
    branch = models.CharField(max_length=100)
    year = models.PositiveSmallIntegerField()
    section = models.CharField(max_length=10)
    mobile = models.CharField(max_length=15)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "student_profiles"
        constraints = [
            models.CheckConstraint(name="student_year_valid", condition=Q(year__gte=1, year__lte=6))
        ]

    def __str__(self):
        return self.roll_number


class StaffProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name="staff_profile")
    department = models.ForeignKey(
        "institution.Department", on_delete=models.PROTECT, related_name="staff"
    )
    employee_code = models.CharField(max_length=30, unique=True)
    designation = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "staff_profiles"

    def __str__(self):
        return self.employee_code


class RosterEntry(models.Model):
    """The institution's own student list, used to mark registrations as a roster match."""

    roll_number = models.CharField(max_length=30, unique=True)
    email = models.EmailField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "student_roster"

    def __str__(self):
        return self.roll_number


class LoginAttempt(models.Model):
    class Kind(models.TextChoices):
        LOGIN = "login", "Login"
        RESET = "reset", "Password reset"
        REGISTER = "register", "Registration"
        VERIFY = "verify", "Email verification"

    kind = models.CharField(max_length=10, choices=Kind)
    identifier_hash = models.CharField(max_length=64)
    ip = models.GenericIPAddressField(null=True)
    user = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    succeeded = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "login_attempts"
        indexes = [
            models.Index(fields=["identifier_hash", "created_at"], name="attempt_identifier_idx"),
            models.Index(fields=["ip", "created_at"], name="attempt_ip_idx"),
        ]

    def __str__(self):
        return f"{self.kind} {self.created_at}"
