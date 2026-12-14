from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import admin_permission_required, admin_required
from attendance.audit import log_audit
from attendance.models import AuditLog
from .forms import DepartmentForm
from .models import Department


@admin_required
def department_list(request):
    query = request.GET.get("q", "").strip()
    departments = Department.objects.annotate(
        employee_count=Count("employees", filter=Q(employees__account_status="ACTIVE")),
        total_employees=Count("employees"),
    )
    if query:
        departments = departments.filter(Q(name__icontains=query) | Q(code__icontains=query))
    return render(
        request,
        "admin/departments.html",
        {"departments": departments, "query": query, "form": DepartmentForm()},
    )


@admin_permission_required("can_manage_employees")
def department_create(request):
    form = DepartmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        dept = form.save()
        log_audit(
            request=request,
            action=AuditLog.Action.CREATE,
            target_model="Department",
            target_id=dept.pk,
            new_value={"name": dept.name, "code": dept.code},
            description=f"Created department {dept.name} ({dept.code}).",
        )
        messages.success(request, f"Department '{dept.name}' created successfully.")
        return redirect("departments:list")
    return render(request, "admin/department_form.html", {"form": form, "mode": "Add"})


@admin_permission_required("can_manage_employees")
def department_edit(request, pk):
    dept = get_object_or_404(Department, pk=pk)
    prev = {"name": dept.name, "code": dept.code, "is_active": dept.is_active}
    form = DepartmentForm(request.POST or None, instance=dept)
    if request.method == "POST" and form.is_valid():
        dept = form.save()
        log_audit(
            request=request,
            action=AuditLog.Action.UPDATE,
            target_model="Department",
            target_id=dept.pk,
            previous_value=prev,
            new_value={"name": dept.name, "code": dept.code, "is_active": dept.is_active},
            description=f"Updated department {dept.name} ({dept.code}).",
        )
        messages.success(request, f"Department '{dept.name}' updated.")
        return redirect("departments:list")
    return render(request, "admin/department_form.html", {"form": form, "mode": "Edit", "department": dept})


@admin_permission_required("can_manage_employees")
@require_POST
def department_delete(request, pk):
    dept = get_object_or_404(Department, pk=pk)
    if dept.employees.exists():
        dept.is_active = False
        dept.save(update_fields=["is_active"])
        log_audit(
            request=request,
            action=AuditLog.Action.UPDATE,
            target_model="Department",
            target_id=dept.pk,
            new_value={"is_active": False},
            description=f"Deactivated department {dept.name} (has linked employees).",
        )
        messages.warning(request, f"Department '{dept.name}' has employees, so it was deactivated instead of deleted.")
    else:
        name = dept.name
        dept.delete()
        log_audit(
            request=request,
            action=AuditLog.Action.DELETE,
            target_model="Department",
            target_id=pk,
            previous_value={"name": name},
            description=f"Deleted department {name}.",
        )
        messages.success(request, f"Department '{name}' deleted.")
    return redirect("departments:list")
