from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from attendance.audit import log_audit
from attendance.models import AuditLog
from .decorators import admin_permission_required
from .forms import AdminAccountCreateForm, AdminAccountEditForm, LoginForm
from .models import User


def login_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard_redirect")

    form = LoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.user_cache
        login(request, user)
        if not form.cleaned_data.get("remember_me"):
            request.session.set_expiry(0)
        else:
            request.session.set_expiry(60 * 60 * 24 * 14)

        log_audit(
            request=request,
            actor=user,
            action=AuditLog.Action.LOGIN,
            target_model="User",
            target_id=user.pk,
            description=f"{user.username} ({user.role}) signed in.",
        )
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect("accounts:dashboard_redirect")

    return render(request, "authentication/login.html", {"form": form})


@login_required
def logout_view(request):
    if request.method == "POST":
        log_audit(
            request=request,
            actor=request.user,
            action=AuditLog.Action.LOGOUT,
            target_model="User",
            target_id=request.user.pk,
            description=f"{request.user.username} signed out.",
        )
        logout(request)
        messages.info(request, "You have been securely logged out.")
    return redirect("accounts:login")


@login_required
def dashboard_redirect(request):
    if request.user.is_admin_role:
        return redirect("attendance:admin_dashboard")
    return redirect("attendance:employee_attendance")


@login_required
def change_password_view(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    for field in form.fields.values():
        field.widget.attrs["class"] = "form-control"
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, "Your password has been updated successfully.")
        return redirect("accounts:change_password")

    base_tpl = "admin/base_admin.html" if request.user.is_admin_role else "employee/base_employee.html"
    return render(request, "authentication/change_password.html", {"form": form, "base_template": base_tpl})


@admin_permission_required("can_manage_admins")
def admin_account_list(request):
    admins = User.objects.filter(role=User.Role.ADMIN).order_by("-is_superuser", "username")
    return render(request, "admin/admin_accounts.html", {"admins": admins})


@admin_permission_required("can_manage_admins")
def admin_account_create(request):
    form = AdminAccountCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        admin_user = form.save(commit=False)
        admin_user.role = User.Role.ADMIN
        admin_user.is_staff = True
        admin_user.set_password(form.cleaned_data["password"])
        admin_user.save()
        log_audit(
            request=request,
            action=AuditLog.Action.ADMIN_MANAGE,
            target_model="User",
            target_id=admin_user.pk,
            new_value={"username": admin_user.username, "role": admin_user.role},
            description=f"Created admin account '{admin_user.username}'.",
        )
        messages.success(request, f"Admin account '{admin_user.username}' created.")
        return redirect("accounts:admin_account_list")
    return render(request, "admin/admin_account_form.html", {"form": form, "mode": "Create"})


@admin_permission_required("can_manage_admins")
def admin_account_edit(request, pk):
    target_user = get_object_or_404(User, pk=pk, role=User.Role.ADMIN)
    form = AdminAccountEditForm(request.POST or None, instance=target_user)
    if request.method == "POST" and form.is_valid():
        prev = {
            "is_active": target_user.is_active,
            "can_manage_employees": target_user.can_manage_employees,
            "can_edit_attendance": target_user.can_edit_attendance,
            "can_manage_settings": target_user.can_manage_settings,
            "can_manage_admins": target_user.can_manage_admins,
            "can_export_reports": target_user.can_export_reports,
        }
        updated = form.save(commit=False)
        new_pwd = form.cleaned_data.get("new_password")
        if new_pwd:
            updated.set_password(new_pwd)
        updated.save()
        log_audit(
            request=request,
            action=AuditLog.Action.ADMIN_MANAGE,
            target_model="User",
            target_id=updated.pk,
            previous_value=prev,
            new_value={
                "is_active": updated.is_active,
                "can_manage_employees": updated.can_manage_employees,
                "can_edit_attendance": updated.can_edit_attendance,
                "can_manage_settings": updated.can_manage_settings,
                "can_manage_admins": updated.can_manage_admins,
                "can_export_reports": updated.can_export_reports,
            },
            description=f"Updated admin permissions for '{updated.username}'.",
        )
        messages.success(request, f"Updated admin account '{updated.username}'.")
        return redirect("accounts:admin_account_list")
    return render(
        request,
        "admin/admin_account_form.html",
        {"form": form, "mode": "Edit", "target_user": target_user},
    )


@admin_permission_required("can_manage_admins")
@require_POST
def admin_account_toggle(request, pk):
    target_user = get_object_or_404(User, pk=pk, role=User.Role.ADMIN)
    if target_user == request.user:
        messages.error(request, "You cannot deactivate your own account.")
        return redirect("accounts:admin_account_list")
    if target_user.is_superuser and not request.user.is_superuser:
        messages.error(request, "Only a superuser can deactivate another superuser.")
        return redirect("accounts:admin_account_list")
    target_user.is_active = not target_user.is_active
    target_user.save(update_fields=["is_active"])
    log_audit(
        request=request,
        action=AuditLog.Action.ADMIN_MANAGE,
        target_model="User",
        target_id=target_user.pk,
        new_value={"is_active": target_user.is_active},
        description=f"{'Activated' if target_user.is_active else 'Deactivated'} admin '{target_user.username}'.",
    )
    messages.success(request, f"Admin '{target_user.username}' is now {'Active' if target_user.is_active else 'Inactive'}.")
    return redirect("accounts:admin_account_list")
