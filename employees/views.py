from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import admin_permission_required, admin_required
from accounts.models import User
from attendance.audit import log_audit
from attendance.models import Attendance, AuditLog
from departments.models import Department
from .forms import EmployeeCreateForm, EmployeeEditForm
from .models import Employee


@admin_required
def employee_list(request):
    query = request.GET.get("q", "").strip()
    dept_id = request.GET.get("department", "").strip()
    status_filter = request.GET.get("status", "").strip()
    face_filter = request.GET.get("face_status", "").strip()

    qs = Employee.objects.select_related("department", "user").all()
    if query:
        qs = qs.filter(
            Q(full_name__icontains=query)
            | Q(employee_id__icontains=query)
            | Q(email__icontains=query)
            | Q(phone_number__icontains=query)
            | Q(designation__icontains=query)
        )
    if dept_id:
        qs = qs.filter(department_id=dept_id)
    if status_filter:
        qs = qs.filter(account_status=status_filter)
    if face_filter:
        qs = qs.filter(face_registration_status=face_filter)

    paginator = Paginator(qs, 15)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "page_obj": page_obj,
        "employees": page_obj.object_list,
        "departments": Department.objects.filter(is_active=True),
        "query": query,
        "dept_id": dept_id,
        "status_filter": status_filter,
        "face_filter": face_filter,
        "status_choices": Employee.AccountStatus.choices,
        "face_choices": Employee.FaceStatus.choices,
    }
    return render(request, "admin/employees.html", context)


@admin_permission_required("can_manage_employees")
@transaction.atomic
def employee_create(request):
    form = EmployeeCreateForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        employee = form.save(commit=False)
        employee.employee_id = Employee.generate_employee_id()

        username = form.cleaned_data.get("portal_username") or employee.employee_id.lower()
        while User.objects.filter(username__iexact=username).exists():
            username = f"{username}_1"
        raw_password = form.cleaned_data.get("portal_password") or "Employee@123"

        name_parts = employee.full_name.split(None, 1)
        user = User.objects.create_user(
            username=username,
            email=employee.email,
            password=raw_password,
            first_name=name_parts[0],
            last_name=name_parts[1] if len(name_parts) > 1 else "",
            role=User.Role.EMPLOYEE,
            is_active=(employee.account_status == Employee.AccountStatus.ACTIVE),
        )
        employee.user = user
        employee.save()

        log_audit(
            request=request,
            action=AuditLog.Action.CREATE,
            target_model="Employee",
            target_id=employee.employee_id,
            new_value={
                "employee_id": employee.employee_id,
                "full_name": employee.full_name,
                "email": employee.email,
                "department": employee.department.name if employee.department else None,
                "portal_username": username,
            },
            description=f"Added employee {employee.full_name} ({employee.employee_id}) with login '{username}'.",
        )
        messages.success(
            request,
            f"Employee {employee.full_name} ({employee.employee_id}) created! Login username: {username}",
        )
        return redirect("employees:detail", pk=employee.pk)

    return render(request, "admin/employee_form.html", {"form": form, "mode": "Add"})


@admin_required
def employee_detail(request, pk):
    employee = get_object_or_404(Employee.objects.select_related("department", "user"), pk=pk)
    recent_attendance = Attendance.objects.filter(employee=employee).order_by("-date")[:15]
    today = timezone.localdate()
    month_records = Attendance.objects.filter(employee=employee, date__year=today.year, date__month=today.month)
    stats = {
        "present": month_records.filter(status__in=[Attendance.Status.PRESENT, Attendance.Status.WFH]).count(),
        "late": month_records.filter(status=Attendance.Status.LATE).count(),
        "absent": month_records.filter(status=Attendance.Status.ABSENT).count(),
        "half_day": month_records.filter(status=Attendance.Status.HALF_DAY).count(),
        "leave": month_records.filter(status=Attendance.Status.LEAVE).count(),
        "face_samples": employee.face_embeddings.filter(is_active=True).count(),
    }
    return render(
        request,
        "admin/employee_detail.html",
        {"employee": employee, "recent_attendance": recent_attendance, "stats": stats},
    )


@admin_permission_required("can_manage_employees")
@transaction.atomic
def employee_edit(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    prev = {
        "full_name": employee.full_name,
        "email": employee.email,
        "department": employee.department.name if employee.department else None,
        "designation": employee.designation,
        "account_status": employee.account_status,
    }
    form = EmployeeEditForm(request.POST or None, request.FILES or None, instance=employee)
    if request.method == "POST" and form.is_valid():
        employee = form.save()
        if employee.user:
            employee.user.email = employee.email
            employee.user.is_active = employee.account_status == Employee.AccountStatus.ACTIVE
            name_parts = employee.full_name.split(None, 1)
            employee.user.first_name = name_parts[0]
            employee.user.last_name = name_parts[1] if len(name_parts) > 1 else ""
            new_pwd = form.cleaned_data.get("reset_password")
            if new_pwd:
                employee.user.set_password(new_pwd)
            employee.user.save()

        if employee.account_status != Employee.AccountStatus.ACTIVE:
            employee.face_embeddings.filter(is_active=True).update(is_active=False)
        else:
            # Reactivate existing templates if employee is reactivated
            if employee.face_registration_status == Employee.FaceStatus.REGISTERED:
                employee.face_embeddings.update(is_active=True)

        log_audit(
            request=request,
            action=AuditLog.Action.UPDATE,
            target_model="Employee",
            target_id=employee.employee_id,
            previous_value=prev,
            new_value={
                "full_name": employee.full_name,
                "email": employee.email,
                "department": employee.department.name if employee.department else None,
                "designation": employee.designation,
                "account_status": employee.account_status,
            },
            description=f"Updated employee {employee.full_name} ({employee.employee_id}).",
        )
        messages.success(request, f"Employee {employee.full_name} updated successfully.")
        return redirect("employees:detail", pk=employee.pk)

    return render(request, "admin/employee_form.html", {"form": form, "mode": "Edit", "employee": employee})


@admin_permission_required("can_manage_employees")
@require_POST
@transaction.atomic
def employee_toggle_status(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    prev_status = employee.account_status
    if employee.account_status == Employee.AccountStatus.ACTIVE:
        employee.account_status = Employee.AccountStatus.INACTIVE
        if employee.user:
            employee.user.is_active = False
            employee.user.save(update_fields=["is_active"])
        employee.face_embeddings.filter(is_active=True).update(is_active=False)
        msg = f"Employee {employee.full_name} deactivated."
    else:
        employee.account_status = Employee.AccountStatus.ACTIVE
        if employee.user:
            employee.user.is_active = True
            employee.user.save(update_fields=["is_active"])
        if employee.face_registration_status == Employee.FaceStatus.REGISTERED:
            employee.face_embeddings.update(is_active=True)
        msg = f"Employee {employee.full_name} activated."

    employee.save(update_fields=["account_status", "updated_at"])
    log_audit(
        request=request,
        action=AuditLog.Action.UPDATE,
        target_model="Employee",
        target_id=employee.employee_id,
        previous_value={"account_status": prev_status},
        new_value={"account_status": employee.account_status},
        description=msg,
    )
    messages.success(request, msg)
    return redirect("employees:list")


@admin_permission_required("can_manage_employees")
@require_POST
@transaction.atomic
def employee_delete(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    emp_id = employee.employee_id
    full_name = employee.full_name
    linked_user = employee.user
    employee.delete()
    if linked_user and linked_user.role == User.Role.EMPLOYEE and not linked_user.is_superuser:
        linked_user.delete()

    log_audit(
        request=request,
        action=AuditLog.Action.DELETE,
        target_model="Employee",
        target_id=emp_id,
        previous_value={"employee_id": emp_id, "full_name": full_name},
        description=f"Deleted employee {full_name} ({emp_id}) and associated biometric/attendance records.",
    )
    messages.success(request, f"Employee {full_name} ({emp_id}) permanently deleted.")
    return redirect("employees:list")
