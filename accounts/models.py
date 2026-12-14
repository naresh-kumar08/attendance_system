from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom user model supporting Role-Based Access Control (Admin / Employee)."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        EMPLOYEE = "EMPLOYEE", "Employee"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.EMPLOYEE,
        db_index=True,
    )
    # Granular admin permission flags (applicable when role == ADMIN)
    can_manage_employees = models.BooleanField(default=True)
    can_edit_attendance = models.BooleanField(default=True)
    can_manage_settings = models.BooleanField(default=True)
    can_manage_admins = models.BooleanField(default=False)
    can_export_reports = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def is_admin_role(self) -> bool:
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def is_employee_role(self) -> bool:
        return self.role == self.Role.EMPLOYEE and not self.is_superuser

    def has_admin_perm(self, perm_field: str) -> bool:
        if self.is_superuser:
            return True
        if self.role != self.Role.ADMIN:
            return False
        return bool(getattr(self, perm_field, False))

    def __str__(self) -> str:
        return f"{self.username} ({self.get_role_display()})"
