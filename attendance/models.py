from datetime import datetime, time, timedelta
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class AttendanceSettings(models.Model):
    """Singleton configuration for office timings, thresholds, and attendance rules."""

    company_name = models.CharField(max_length=150, default="PulseFace HRMS")
    office_start_time = models.TimeField(default=time(9, 30))
    office_end_time = models.TimeField(default=time(18, 30))
    grace_period_minutes = models.PositiveIntegerField(default=15)
    half_day_threshold_hours = models.FloatField(default=4.0)
    full_day_threshold_hours = models.FloatField(default=8.0)
    overtime_threshold_hours = models.FloatField(default=8.5)
    # List of weekday ints: 0=Monday .. 6=Sunday. Default [6] = Sunday off.
    weekly_off_days = models.JSONField(default=list)
    # Face recognition cosine similarity threshold (SFace recommended: 0.363 - 0.45)
    face_match_threshold = models.FloatField(default=0.40)
    # Liveness minimum composite score (0.0 - 1.0)
    liveness_min_score = models.FloatField(default=0.45)
    require_liveness_challenge = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="settings_updates",
    )

    class Meta:
        verbose_name = "Attendance Settings"
        verbose_name_plural = "Attendance Settings"

    @classmethod
    def get_solo(cls) -> "AttendanceSettings":
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create(weekly_off_days=[6])
        return obj

    def is_weekly_off(self, target_date) -> bool:
        off_days = self.weekly_off_days if isinstance(self.weekly_off_days, list) else [6]
        return target_date.weekday() in off_days

    def __str__(self) -> str:
        return f"{self.company_name} Rules ({self.office_start_time} - {self.office_end_time})"


class Holiday(models.Model):
    """Official holidays and non-working days."""

    class HolidayType(models.TextChoices):
        PUBLIC = "PUBLIC", "Public Holiday"
        COMPANY = "COMPANY", "Company Holiday"
        OPTIONAL = "OPTIONAL", "Optional Holiday"

    name = models.CharField(max_length=150)
    date = models.DateField(unique=True, db_index=True)
    holiday_type = models.CharField(
        max_length=20,
        choices=HolidayType.choices,
        default=HolidayType.PUBLIC,
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date"]

    def __str__(self) -> str:
        return f"{self.name} ({self.date})"


class Leave(models.Model):
    """Employee leave or Work-From-Home requests."""

    class LeaveType(models.TextChoices):
        CASUAL = "CASUAL", "Casual Leave"
        SICK = "SICK", "Sick Leave"
        EARNED = "EARNED", "Earned Leave"
        UNPAID = "UNPAID", "Unpaid Leave"
        WFH = "WFH", "Work From Home"

    class LeaveStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.CASCADE,
        related_name="leaves",
    )
    start_date = models.DateField()
    end_date = models.DateField()
    leave_type = models.CharField(max_length=20, choices=LeaveType.choices, default=LeaveType.CASUAL)
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=LeaveStatus.choices, default=LeaveStatus.PENDING)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_leaves",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.employee.employee_id} - {self.get_leave_type_display()} ({self.start_date} to {self.end_date})"


class Attendance(models.Model):
    """Daily employee attendance record with unique (employee, date) constraint."""

    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        ABSENT = "ABSENT", "Absent"
        LATE = "LATE", "Late"
        HALF_DAY = "HALF_DAY", "Half Day"
        LEAVE = "LEAVE", "Leave"
        WFH = "WFH", "Work From Home"
        HOLIDAY = "HOLIDAY", "Holiday"

    class Method(models.TextChoices):
        FACE = "FACE", "Face Recognition"
        MANUAL = "MANUAL", "Manual Admin Entry"

    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.CASCADE,
        related_name="attendances",
    )
    date = models.DateField(default=timezone.localdate, db_index=True)
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PRESENT, db_index=True)
    working_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    late_minutes = models.PositiveIntegerField(default=0)
    early_departure_minutes = models.PositiveIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)
    check_in_method = models.CharField(max_length=16, choices=Method.choices, default=Method.FACE)
    check_out_method = models.CharField(max_length=16, choices=Method.choices, null=True, blank=True)
    recognition_confidence = models.FloatField(null=True, blank=True)
    liveness_score = models.FloatField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-check_in"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "date"],
                name="unique_employee_daily_attendance",
            )
        ]
        indexes = [
            models.Index(fields=["date", "status"]),
            models.Index(fields=["employee", "date"]),
        ]

    def recalculate_metrics(self, rules: "AttendanceSettings | None" = None, preserve_explicit_status: bool = False):
        """Calculate late arrival, early departure, working hours, overtime, and status."""
        if rules is None:
            rules = AttendanceSettings.get_solo()

        tz = timezone.get_current_timezone()
        start_dt = timezone.make_aware(datetime.combine(self.date, rules.office_start_time), tz)
        grace_dt = start_dt + timedelta(minutes=rules.grace_period_minutes)
        end_dt = timezone.make_aware(datetime.combine(self.date, rules.office_end_time), tz)

        # Late arrival
        if self.check_in:
            check_in_local = timezone.localtime(self.check_in, tz)
            if check_in_local > grace_dt:
                self.late_minutes = max(1, int((check_in_local - start_dt).total_seconds() // 60))
                if not preserve_explicit_status and self.status in (self.Status.PRESENT, self.Status.LATE):
                    self.status = self.Status.LATE
            else:
                self.late_minutes = 0
                if not preserve_explicit_status and self.status == self.Status.LATE:
                    self.status = self.Status.PRESENT
        else:
            self.late_minutes = 0

        # Working hours, early departure & overtime
        if self.check_in and self.check_out and self.check_out >= self.check_in:
            duration_hours = (self.check_out - self.check_in).total_seconds() / 3600.0
            self.working_hours = Decimal(f"{duration_hours:.2f}")

            check_out_local = timezone.localtime(self.check_out, tz)
            if check_out_local < end_dt:
                self.early_departure_minutes = int((end_dt - check_out_local).total_seconds() // 60)
            else:
                self.early_departure_minutes = 0

            if duration_hours > rules.overtime_threshold_hours:
                self.overtime_minutes = max(
                    0,
                    int(round((duration_hours - rules.full_day_threshold_hours) * 60)),
                )
            else:
                self.overtime_minutes = 0

            if not preserve_explicit_status and self.status in (
                self.Status.PRESENT,
                self.Status.LATE,
                self.Status.HALF_DAY,
            ):
                if duration_hours < rules.half_day_threshold_hours:
                    self.status = self.Status.HALF_DAY
        else:
            self.working_hours = Decimal("0.00")
            self.early_departure_minutes = 0
            self.overtime_minutes = 0

    def __str__(self) -> str:
        return f"{self.employee.employee_id} - {self.date} ({self.status})"


class AuditLog(models.Model):
    """Immutable audit trail for manual attendance edits, deletions, enrollments, and admin actions."""

    class Action(models.TextChoices):
        CREATE = "CREATE", "Create"
        UPDATE = "UPDATE", "Update"
        DELETE = "DELETE", "Delete"
        FACE_ENROLL = "FACE_ENROLL", "Face Enrollment"
        FACE_UPDATE = "FACE_UPDATE", "Face Re-enrollment"
        CHECK_IN = "CHECK_IN", "Check In"
        CHECK_OUT = "CHECK_OUT", "Check Out"
        SETTINGS_UPDATE = "SETTINGS_UPDATE", "Settings Update"
        ADMIN_MANAGE = "ADMIN_MANAGE", "Admin Management"
        LOGIN = "LOGIN", "User Login"
        LOGOUT = "LOGOUT", "User Logout"
        EXPORT = "EXPORT", "Report Export"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor_username = models.CharField(max_length=150, default="system")
    action = models.CharField(max_length=30, choices=Action.choices, db_index=True)
    target_model = models.CharField(max_length=64, db_index=True)
    target_id = models.CharField(max_length=64, blank=True)
    previous_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    description = models.TextField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self) -> str:
        return f"[{self.timestamp:%Y-%m-%d %H:%M}] {self.actor_username} - {self.action} on {self.target_model}"
