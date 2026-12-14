from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "is_active", "is_superuser")
    list_filter = ("role", "is_active", "is_superuser")
    fieldsets = BaseUserAdmin.fieldsets + (
        (
            "Role & Admin Permissions",
            {
                "fields": (
                    "role",
                    "can_manage_employees",
                    "can_edit_attendance",
                    "can_manage_settings",
                    "can_manage_admins",
                    "can_export_reports",
                )
            },
        ),
    )
