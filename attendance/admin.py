from django.contrib import admin
from .models import Attendance, AttendanceSettings, AuditLog, Holiday, Leave


@admin.register(AttendanceSettings)
class AttendanceSettingsAdmin(admin.ModelAdmin):
    list_display = ("company_name", "office_start_time", "office_end_time", "grace_period_minutes", "face_match_threshold")


@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ("date", "name", "holiday_type", "is_active")
    list_filter = ("holiday_type", "is_active")


@admin.register(Leave)
class LeaveAdmin(admin.ModelAdmin):
    list_display = ("employee", "leave_type", "start_date", "end_date", "status")
    list_filter = ("status", "leave_type")


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("employee", "date", "check_in", "check_out", "status", "working_hours", "late_minutes")
    list_filter = ("status", "date", "check_in_method")
    search_fields = ("employee__employee_id", "employee__full_name")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "actor_username", "action", "target_model", "target_id")
    list_filter = ("action", "target_model")
    readonly_fields = ("timestamp",)
