from django.contrib import admin
from .models import Employee


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = (
        "employee_id",
        "full_name",
        "email",
        "department",
        "account_status",
        "face_registration_status",
    )
    list_filter = ("account_status", "face_registration_status", "department")
    search_fields = ("employee_id", "full_name", "email", "phone_number")
    readonly_fields = ("employee_id", "created_at", "updated_at")
