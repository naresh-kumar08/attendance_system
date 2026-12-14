from django.conf import settings
from django.db import models
from django.utils import timezone


class Employee(models.Model):
    """Employee master profile kept separate from biometric FaceEmbedding records."""

    class AccountStatus(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"
        SUSPENDED = "SUSPENDED", "Suspended"

    class FaceStatus(models.TextChoices):
        NOT_REGISTERED = "NOT_REGISTERED", "Not Registered"
        REGISTERED = "REGISTERED", "Registered"
        NEEDS_REENROLL = "NEEDS_REENROLL", "Needs Re-enrollment"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employee_profile",
    )
    employee_id = models.CharField(max_length=24, unique=True, editable=False, db_index=True)
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    phone_number = models.CharField(max_length=20)
    department = models.ForeignKey(
        "departments.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employees",
    )
    designation = models.CharField(max_length=120)
    joining_date = models.DateField(default=timezone.localdate)
    profile_photo = models.ImageField(upload_to="employee_photos/", null=True, blank=True)
    account_status = models.CharField(
        max_length=20,
        choices=AccountStatus.choices,
        default=AccountStatus.ACTIVE,
        db_index=True,
    )
    face_registration_status = models.CharField(
        max_length=24,
        choices=FaceStatus.choices,
        default=FaceStatus.NOT_REGISTERED,
        db_index=True,
    )
    biometric_consent = models.BooleanField(default=False)
    biometric_consent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "full_name"]

    @classmethod
    def generate_employee_id(cls) -> str:
        year = timezone.localdate().year
        prefix = f"EMP-{year}-"
        last_emp = (
            cls.objects.filter(employee_id__startswith=prefix)
            .order_by("-employee_id")
            .first()
        )
        next_num = 1
        if last_emp:
            try:
                next_num = int(last_emp.employee_id.split("-")[-1]) + 1
            except (ValueError, IndexError):
                next_num = cls.objects.count() + 1
        candidate = f"{prefix}{next_num:04d}"
        while cls.objects.filter(employee_id=candidate).exists():
            next_num += 1
            candidate = f"{prefix}{next_num:04d}"
        return candidate

    def save(self, *args, **kwargs):
        if not self.employee_id:
            self.employee_id = self.generate_employee_id()
        super().save(*args, **kwargs)

    @property
    def is_active_employee(self) -> bool:
        return self.account_status == self.AccountStatus.ACTIVE

    @property
    def initials(self) -> str:
        parts = [p[0].upper() for p in self.full_name.split() if p]
        return "".join(parts[:2]) or "EM"

    def __str__(self) -> str:
        return f"{self.full_name} ({self.employee_id})"
