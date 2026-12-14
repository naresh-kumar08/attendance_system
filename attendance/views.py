import json
from datetime import date, datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import admin_permission_required, admin_required
from departments.models import Department
from employees.models import Employee
from .audit import log_audit
from .forms import (
    AttendanceEditForm,
    AttendanceSettingsForm,
    HolidayForm,
    LeaveRequestForm,
    ManualAttendanceForm,
)
from .models import Attendance, AttendanceSettings, AuditLog, Holiday, Leave


def _resolve_date_range(request):
    today = timezone.localdate()
    range_key = request.GET.get("range", "today")
    start_str = request.GET.get("start_date", "")
    end_str = request.GET.get("end_date", "")

    if range_key == "yesterday":
        start_d = end_d = today - timedelta(days=1)
    elif range_key == "week":
        start_d = today - timedelta(days=today.weekday())
        end_d = today
    elif range_key == "month":
        start_d = today.replace(day=1)
        end_d = today
    elif range_key == "custom" and start_str and end_str:
        try:
            start_d = date.fromisoformat(start_str)
            end_d = date.fromisoformat(end_str)
            if end_d < start_d:
                start_d, end_d = end_d, start_d
        except ValueError:
            range_key = "today"
            start_d = end_d = today
    else:
        range_key = "today"
        start_d = end_d = today
    return range_key, start_d, end_d


@admin_required
def admin_dashboard(request):
    today = timezone.localdate()
    range_key, start_d, end_d = _resolve_date_range(request)

    active_employees = Employee.objects.filter(account_status=Employee.AccountStatus.ACTIVE)
    total_employees = active_employees.count()

    # Daily snapshot cards (computed for today or the selected single/end day)
    snapshot_date = end_d if range_key in ("today", "yesterday") else today
    day_records = Attendance.objects.filter(date=snapshot_date, employee__account_status=Employee.AccountStatus.ACTIVE)

    present_count = day_records.filter(
        status__in=[Attendance.Status.PRESENT, Attendance.Status.LATE, Attendance.Status.WFH, Attendance.Status.HALF_DAY]
    ).count()
    late_count = day_records.filter(status=Attendance.Status.LATE).count()
    on_leave_count = day_records.filter(status=Attendance.Status.LEAVE).count()
    explicit_absent = day_records.filter(status=Attendance.Status.ABSENT).count()

    # Employees with no record at all on snapshot_date (and not on approved leave) count toward absent on working days
    recorded_emp_ids = set(day_records.values_list("employee_id", flat=True))
    approved_leave_emp_ids = set(
        Leave.objects.filter(
            status=Leave.LeaveStatus.APPROVED,
            start_date__lte=snapshot_date,
            end_date__gte=snapshot_date,
        ).values_list("employee_id", flat=True)
    )
    on_leave_total = len(approved_leave_emp_ids | set(day_records.filter(status=Attendance.Status.LEAVE).values_list("employee_id", flat=True)))

    rules = AttendanceSettings.get_solo()
    is_off_day = rules.is_weekly_off(snapshot_date) or Holiday.objects.filter(date=snapshot_date, is_active=True).exists()
    if is_off_day:
        absent_count = explicit_absent
    else:
        unmarked_absent = max(0, total_employees - len(recorded_emp_ids | approved_leave_emp_ids))
        absent_count = explicit_absent + unmarked_absent

    attendance_pct = round((present_count / total_employees) * 100, 1) if total_employees > 0 else 0.0

    # Weekly Chart (last 7 days ending at today)
    weekly_labels, weekly_present, weekly_late, weekly_absent = [], [], [], []
    for offset in range(6, -1, -1):
        d = today - timedelta(days=offset)
        weekly_labels.append(d.strftime("%a %d"))
        d_recs = Attendance.objects.filter(date=d, employee__account_status=Employee.AccountStatus.ACTIVE)
        p_cnt = d_recs.filter(status__in=[Attendance.Status.PRESENT, Attendance.Status.WFH, Attendance.Status.HALF_DAY]).count()
        l_cnt = d_recs.filter(status=Attendance.Status.LATE).count()
        a_cnt = d_recs.filter(status=Attendance.Status.ABSENT).count()
        if a_cnt == 0 and not rules.is_weekly_off(d) and not Holiday.objects.filter(date=d, is_active=True).exists():
            rec_cnt = d_recs.count()
            if rec_cnt > 0:
                a_cnt = max(0, total_employees - rec_cnt)
        weekly_present.append(p_cnt)
        weekly_late.append(l_cnt)
        weekly_absent.append(a_cnt)

    # Monthly Attendance Chart (last 30 days attendance %)
    monthly_labels, monthly_present_pct = [], []
    for offset in range(29, -1, -1):
        d = today - timedelta(days=offset)
        monthly_labels.append(d.strftime("%d %b"))
        p_total = Attendance.objects.filter(
            date=d,
            employee__account_status=Employee.AccountStatus.ACTIVE,
            status__in=[Attendance.Status.PRESENT, Attendance.Status.LATE, Attendance.Status.WFH, Attendance.Status.HALF_DAY],
        ).count()
        pct = round((p_total / total_employees) * 100, 1) if total_employees else 0
        monthly_present_pct.append(pct)

    # Department-wise Attendance (for selected range)
    dept_labels, dept_present, dept_absent = [], [], []
    for dept in Department.objects.filter(is_active=True).order_by("name"):
        dept_labels.append(dept.name)
        dept_recs = Attendance.objects.filter(
            date__range=(start_d, end_d),
            employee__department=dept,
            employee__account_status=Employee.AccountStatus.ACTIVE,
        )
        dp = dept_recs.filter(
            status__in=[Attendance.Status.PRESENT, Attendance.Status.LATE, Attendance.Status.WFH, Attendance.Status.HALF_DAY]
        ).count()
        da = dept_recs.filter(status=Attendance.Status.ABSENT).count()
        if range_key in ("today", "yesterday") and da == 0 and not is_off_day:
            dept_emp_total = active_employees.filter(department=dept).count()
            da = max(0, dept_emp_total - dept_recs.count())
        dept_present.append(dp)
        dept_absent.append(da)

    # Recent attendance table filtered by selected date range
    recent_attendance = (
        Attendance.objects.select_related("employee", "employee__department")
        .filter(date__range=(start_d, end_d))
        .order_by("-date", "-check_in")[:15]
    )

    chart_payload = {
        "weekly": {
            "labels": weekly_labels,
            "present": weekly_present,
            "late": weekly_late,
            "absent": weekly_absent,
        },
        "monthly": {
            "labels": monthly_labels,
            "rates": monthly_present_pct,
        },
        "department": {
            "labels": dept_labels,
            "present": dept_present,
            "absent": dept_absent,
        },
        "summary_donut": {
            "labels": ["Present", "Late", "Absent", "On Leave"],
            "values": [max(0, present_count - late_count), late_count, absent_count, on_leave_total],
        },
    }

    context = {
        "total_employees": total_employees,
        "present_today": present_count,
        "absent_today": absent_count,
        "late_today": late_count,
        "on_leave_today": on_leave_total,
        "attendance_pct": attendance_pct,
        "recent_attendance": recent_attendance,
        "range_key": range_key,
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "snapshot_date": snapshot_date,
        "chart_json": json.dumps(chart_payload),
    }
    return render(request, "admin/dashboard.html", context)


@admin_required
def kiosk_attendance_view(request):
    today = timezone.localdate()
    rules = AttendanceSettings.get_solo()
    today_logs = Attendance.objects.select_related("employee").filter(date=today).order_by("-updated_at")[:8]
    return render(
        request,
        "admin/kiosk_attendance.html",
        {"today": today, "rules": rules, "today_logs": today_logs, "kiosk_mode": True},
    )


@admin_required
def attendance_history(request):
    query = request.GET.get("q", "").strip()
    dept_id = request.GET.get("department", "").strip()
    status_filter = request.GET.get("status", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    quick_view = request.GET.get("view", "").strip()

    qs = Attendance.objects.select_related("employee", "employee__department").all()
    if query:
        qs = qs.filter(Q(employee__full_name__icontains=query) | Q(employee__employee_id__icontains=query))
    if dept_id:
        qs = qs.filter(employee__department_id=dept_id)
    if status_filter:
        qs = qs.filter(status=status_filter)
    if date_from:
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)
    if quick_view == "early":
        qs = qs.filter(early_departure_minutes__gt=0)
    elif quick_view == "late":
        qs = qs.filter(Q(status=Attendance.Status.LATE) | Q(late_minutes__gt=0))

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "admin/attendance_history.html",
        {
            "page_obj": page_obj,
            "records": page_obj.object_list,
            "departments": Department.objects.filter(is_active=True),
            "status_choices": Attendance.Status.choices,
            "query": query,
            "dept_id": dept_id,
            "status_filter": status_filter,
            "date_from": date_from,
            "date_to": date_to,
            "quick_view": quick_view,
        },
    )


@admin_required
def daily_status_board(request, board_type):
    """Dedicated views for Present, Absent, Late, and Early Departures for a selected date."""
    target_date_str = request.GET.get("date", "").strip()
    try:
        target_date = date.fromisoformat(target_date_str) if target_date_str else timezone.localdate()
    except ValueError:
        target_date = timezone.localdate()

    dept_id = request.GET.get("department", "").strip()
    active_emps = Employee.objects.filter(account_status=Employee.AccountStatus.ACTIVE).select_related("department")
    if dept_id:
        active_emps = active_emps.filter(department_id=dept_id)

    day_records = Attendance.objects.select_related("employee", "employee__department").filter(date=target_date)
    if dept_id:
        day_records = day_records.filter(employee__department_id=dept_id)

    title_map = {
        "present": "Present Employees",
        "absent": "Absent Employees",
        "late": "Late Arrivals",
        "early": "Early Departures",
    }
    board_title = title_map.get(board_type, "Attendance Status")
    unmarked_absent_employees = []

    if board_type == "present":
        records = day_records.filter(
            status__in=[Attendance.Status.PRESENT, Attendance.Status.LATE, Attendance.Status.WFH, Attendance.Status.HALF_DAY]
        )
    elif board_type == "late":
        records = day_records.filter(Q(status=Attendance.Status.LATE) | Q(late_minutes__gt=0))
    elif board_type == "early":
        records = day_records.filter(early_departure_minutes__gt=0)
    elif board_type == "absent":
        records = day_records.filter(status=Attendance.Status.ABSENT)
        recorded_ids = set(day_records.values_list("employee_id", flat=True))
        leave_ids = set(
            Leave.objects.filter(
                status=Leave.LeaveStatus.APPROVED,
                start_date__lte=target_date,
                end_date__gte=target_date,
            ).values_list("employee_id", flat=True)
        )
        unmarked_absent_employees = active_emps.exclude(id__in=(recorded_ids | leave_ids))
    else:
        records = day_records

    return render(
        request,
        "admin/daily_status_board.html",
        {
            "board_type": board_type,
            "board_title": board_title,
            "target_date": target_date.isoformat(),
            "records": records,
            "unmarked_absent_employees": unmarked_absent_employees,
            "departments": Department.objects.filter(is_active=True),
            "dept_id": dept_id,
        },
    )


@admin_permission_required("can_edit_attendance")
@transaction.atomic
def attendance_manual_create(request):
    initial = {"date": timezone.localdate().isoformat()}
    if request.GET.get("employee"):
        initial["employee"] = request.GET.get("employee")
    form = ManualAttendanceForm(request.POST or None, initial=initial)

    if request.method == "POST" and form.is_valid():
        emp = form.cleaned_data["employee"]
        target_date = form.cleaned_data["date"]
        ci_time = form.cleaned_data.get("check_in_time")
        co_time = form.cleaned_data.get("check_out_time")
        status_val = form.cleaned_data["status"]
        remarks = form.cleaned_data.get("remarks", "")

        if Attendance.objects.filter(employee=emp, date=target_date).exists():
            messages.error(
                request,
                f"Attendance record already exists for {emp.full_name} on {target_date}. Edit the existing record instead.",
            )
            return render(request, "admin/attendance_form.html", {"form": form, "mode": "Manual Mark"})

        tz = timezone.get_current_timezone()
        ci_dt = timezone.make_aware(datetime.combine(target_date, ci_time), tz) if ci_time else None
        co_dt = timezone.make_aware(datetime.combine(target_date, co_time), tz) if co_time else None

        record = Attendance(
            employee=emp,
            date=target_date,
            check_in=ci_dt,
            check_out=co_dt,
            status=status_val,
            check_in_method=Attendance.Method.MANUAL,
            check_out_method=Attendance.Method.MANUAL if co_dt else None,
            remarks=remarks,
        )
        rules = AttendanceSettings.get_solo()
        preserve_status = status_val in (
            Attendance.Status.ABSENT,
            Attendance.Status.LEAVE,
            Attendance.Status.WFH,
            Attendance.Status.HOLIDAY,
            Attendance.Status.HALF_DAY,
        )
        record.recalculate_metrics(rules=rules, preserve_explicit_status=preserve_status)
        record.save()

        log_audit(
            request=request,
            action=AuditLog.Action.CREATE,
            target_model="Attendance",
            target_id=record.pk,
            new_value={
                "employee_id": emp.employee_id,
                "date": str(target_date),
                "check_in": ci_dt.isoformat() if ci_dt else None,
                "check_out": co_dt.isoformat() if co_dt else None,
                "status": record.status,
                "remarks": remarks,
            },
            description=f"Manually marked attendance ({record.status}) for {emp.full_name} on {target_date}.",
        )
        messages.success(request, f"Attendance manually recorded for {emp.full_name} on {target_date}.")
        return redirect("attendance:history")

    return render(request, "admin/attendance_form.html", {"form": form, "mode": "Manual Mark"})


@admin_permission_required("can_edit_attendance")
@transaction.atomic
def attendance_edit(request, pk):
    record = get_object_or_404(Attendance.objects.select_related("employee"), pk=pk)
    tz = timezone.get_current_timezone()
    initial = {
        "check_in_time": timezone.localtime(record.check_in, tz).time().replace(second=0, microsecond=0) if record.check_in else None,
        "check_out_time": timezone.localtime(record.check_out, tz).time().replace(second=0, microsecond=0) if record.check_out else None,
        "status": record.status,
        "remarks": record.remarks,
    }
    form = AttendanceEditForm(request.POST or None, initial=initial)

    if request.method == "POST" and form.is_valid():
        prev_snapshot = {
            "check_in": record.check_in.isoformat() if record.check_in else None,
            "check_out": record.check_out.isoformat() if record.check_out else None,
            "status": record.status,
            "working_hours": str(record.working_hours),
            "late_minutes": record.late_minutes,
            "remarks": record.remarks,
        }
        ci_time = form.cleaned_data.get("check_in_time")
        co_time = form.cleaned_data.get("check_out_time")
        status_val = form.cleaned_data["status"]
        remarks = form.cleaned_data["remarks"]

        record.check_in = timezone.make_aware(datetime.combine(record.date, ci_time), tz) if ci_time else None
        record.check_out = timezone.make_aware(datetime.combine(record.date, co_time), tz) if co_time else None
        record.status = status_val
        record.remarks = remarks
        if record.check_in and not record.check_in_method:
            record.check_in_method = Attendance.Method.MANUAL
        if record.check_out:
            record.check_out_method = Attendance.Method.MANUAL

        rules = AttendanceSettings.get_solo()
        record.recalculate_metrics(rules=rules, preserve_explicit_status=True)
        record.save()

        new_snapshot = {
            "check_in": record.check_in.isoformat() if record.check_in else None,
            "check_out": record.check_out.isoformat() if record.check_out else None,
            "status": record.status,
            "working_hours": str(record.working_hours),
            "late_minutes": record.late_minutes,
            "remarks": record.remarks,
        }
        log_audit(
            request=request,
            action=AuditLog.Action.UPDATE,
            target_model="Attendance",
            target_id=record.pk,
            previous_value=prev_snapshot,
            new_value=new_snapshot,
            description=f"Edited attendance for {record.employee.full_name} ({record.employee.employee_id}) on {record.date}. Reason: {remarks}",
        )
        messages.success(request, "Attendance record updated and logged in audit trail.")
        return redirect("attendance:history")

    return render(
        request,
        "admin/attendance_form.html",
        {"form": form, "mode": "Edit", "record": record},
    )


@admin_permission_required("can_edit_attendance")
@require_POST
@transaction.atomic
def attendance_delete(request, pk):
    record = get_object_or_404(Attendance.objects.select_related("employee"), pk=pk)
    snapshot = {
        "employee_id": record.employee.employee_id,
        "employee_name": record.employee.full_name,
        "date": str(record.date),
        "check_in": record.check_in.isoformat() if record.check_in else None,
        "check_out": record.check_out.isoformat() if record.check_out else None,
        "status": record.status,
        "working_hours": str(record.working_hours),
    }
    emp_label = f"{record.employee.full_name} ({record.employee.employee_id}) on {record.date}"
    rec_id = record.pk
    record.delete()

    log_audit(
        request=request,
        action=AuditLog.Action.DELETE,
        target_model="Attendance",
        target_id=rec_id,
        previous_value=snapshot,
        description=f"Deleted incorrect attendance record for {emp_label}.",
    )
    messages.success(request, f"Attendance record for {emp_label} deleted with audit log.")
    return redirect("attendance:history")


@admin_permission_required("can_manage_settings")
def attendance_settings_view(request):
    rules = AttendanceSettings.get_solo()
    prev = {
        "office_start_time": str(rules.office_start_time),
        "office_end_time": str(rules.office_end_time),
        "grace_period_minutes": rules.grace_period_minutes,
        "weekly_off_days": rules.weekly_off_days,
        "face_match_threshold": rules.face_match_threshold,
        "liveness_min_score": rules.liveness_min_score,
    }
    form = AttendanceSettingsForm(request.POST or None, instance=rules)
    if request.method == "POST" and form.is_valid():
        updated = form.save(commit=False)
        updated.updated_by = request.user
        updated.save()
        log_audit(
            request=request,
            action=AuditLog.Action.SETTINGS_UPDATE,
            target_model="AttendanceSettings",
            target_id=updated.pk,
            previous_value=prev,
            new_value={
                "office_start_time": str(updated.office_start_time),
                "office_end_time": str(updated.office_end_time),
                "grace_period_minutes": updated.grace_period_minutes,
                "weekly_off_days": updated.weekly_off_days,
                "face_match_threshold": updated.face_match_threshold,
                "liveness_min_score": updated.liveness_min_score,
            },
            description="Updated office timing, weekly offs, and biometric matching rules.",
        )
        messages.success(request, "Attendance rules & recognition settings saved.")
        return redirect("attendance:settings")
    return render(request, "admin/settings.html", {"form": form, "rules": rules})


@admin_required
def holiday_list(request):
    holidays = Holiday.objects.all().order_by("date")
    form = HolidayForm()
    return render(request, "admin/holidays.html", {"holidays": holidays, "form": form})


@admin_permission_required("can_manage_settings")
@require_POST
def holiday_create(request):
    form = HolidayForm(request.POST)
    if form.is_valid():
        h = form.save()
        log_audit(
            request=request,
            action=AuditLog.Action.CREATE,
            target_model="Holiday",
            target_id=h.pk,
            new_value={"name": h.name, "date": str(h.date), "type": h.holiday_type},
            description=f"Added holiday '{h.name}' on {h.date}.",
        )
        messages.success(request, f"Holiday '{h.name}' ({h.date}) added.")
    else:
        for err in form.errors.values():
            messages.error(request, err.as_text())
    return redirect("attendance:holidays")


@admin_permission_required("can_manage_settings")
@require_POST
def holiday_delete(request, pk):
    h = get_object_or_404(Holiday, pk=pk)
    name, dt = h.name, h.date
    h.delete()
    log_audit(
        request=request,
        action=AuditLog.Action.DELETE,
        target_model="Holiday",
        target_id=pk,
        previous_value={"name": name, "date": str(dt)},
        description=f"Removed holiday '{name}' ({dt}).",
    )
    messages.success(request, f"Holiday '{name}' removed.")
    return redirect("attendance:holidays")


@admin_required
def leave_list(request):
    status_filter = request.GET.get("status", "").strip()
    leaves = Leave.objects.select_related("employee", "employee__department", "approved_by").all()
    if status_filter:
        leaves = leaves.filter(status=status_filter)
    return render(request, "admin/leaves.html", {"leaves": leaves, "status_filter": status_filter})


@admin_permission_required("can_edit_attendance")
@require_POST
@transaction.atomic
def leave_action(request, pk, decision):
    leave = get_object_or_404(Leave.objects.select_related("employee"), pk=pk)
    if decision not in ("approve", "reject"):
        return redirect("attendance:leaves")

    prev_status = leave.status
    leave.status = Leave.LeaveStatus.APPROVED if decision == "approve" else Leave.LeaveStatus.REJECTED
    leave.approved_by = request.user
    leave.save(update_fields=["status", "approved_by", "updated_at"])

    if leave.status == Leave.LeaveStatus.APPROVED:
        target_status = Attendance.Status.WFH if leave.leave_type == Leave.LeaveType.WFH else Attendance.Status.LEAVE
        cur = leave.start_date
        while cur <= leave.end_date:
            Attendance.objects.update_or_create(
                employee=leave.employee,
                date=cur,
                defaults={
                    "status": target_status,
                    "remarks": f"Approved {leave.get_leave_type_display()}: {leave.reason[:120]}",
                },
            )
            cur += timedelta(days=1)

    log_audit(
        request=request,
        action=AuditLog.Action.UPDATE,
        target_model="Leave",
        target_id=leave.pk,
        previous_value={"status": prev_status},
        new_value={"status": leave.status},
        description=f"{leave.status.title()} {leave.get_leave_type_display()} for {leave.employee.full_name} ({leave.start_date} to {leave.end_date}).",
    )
    messages.success(request, f"Leave request {leave.get_status_display().lower()}.")
    return redirect("attendance:leaves")


@admin_required
def activity_logs_view(request):
    action_filter = request.GET.get("action", "").strip()
    query = request.GET.get("q", "").strip()
    logs = AuditLog.objects.select_related("actor").all()
    if action_filter:
        logs = logs.filter(action=action_filter)
    if query:
        logs = logs.filter(
            Q(actor_username__icontains=query)
            | Q(target_model__icontains=query)
            | Q(target_id__icontains=query)
            | Q(description__icontains=query)
        )
    paginator = Paginator(logs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "admin/activity_logs.html",
        {
            "page_obj": page_obj,
            "logs": page_obj.object_list,
            "action_choices": AuditLog.Action.choices,
            "action_filter": action_filter,
            "query": query,
        },
    )


# ======================== EMPLOYEE PORTAL VIEWS ========================

@login_required
def employee_attendance_view(request):
    if request.user.is_admin_role:
        return redirect("attendance:kiosk")

    employee = getattr(request.user, "employee_profile", None)
    today = timezone.localdate()
    today_record = Attendance.objects.filter(employee=employee, date=today).first() if employee else None
    rules = AttendanceSettings.get_solo()

    if today_record is None or today_record.check_in is None:
        next_action = "Check In"
    elif today_record.check_out is None:
        next_action = "Check Out"
    else:
        next_action = "Completed"

    return render(
        request,
        "employee/mark_attendance.html",
        {
            "employee": employee,
            "today": today,
            "today_record": today_record,
            "next_action": next_action,
            "rules": rules,
        },
    )


@login_required
def employee_history_view(request):
    if request.user.is_admin_role:
        return redirect("attendance:history")

    employee = getattr(request.user, "employee_profile", None)
    if employee is None:
        messages.warning(request, "No employee profile is linked to your account.")
        return redirect("attendance:employee_attendance")

    status_filter = request.GET.get("status", "").strip()
    month_filter = request.GET.get("month", "").strip()  # YYYY-MM

    qs = Attendance.objects.filter(employee=employee).order_by("-date")
    if status_filter:
        qs = qs.filter(status=status_filter)
    if month_filter and "-" in month_filter:
        try:
            y, m = [int(x) for x in month_filter.split("-", 1)]
            qs = qs.filter(date__year=y, date__month=m)
        except ValueError:
            pass

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "employee/history.html",
        {
            "employee": employee,
            "page_obj": page_obj,
            "records": page_obj.object_list,
            "status_choices": Attendance.Status.choices,
            "status_filter": status_filter,
            "month_filter": month_filter,
        },
    )


@login_required
def employee_summary_view(request):
    if request.user.is_admin_role:
        return redirect("attendance:admin_dashboard")

    employee = getattr(request.user, "employee_profile", None)
    if employee is None:
        messages.warning(request, "No employee profile is linked to your account.")
        return redirect("attendance:employee_attendance")

    today = timezone.localdate()
    month_str = request.GET.get("month", f"{today.year}-{today.month:02d}")
    try:
        sel_year, sel_month = [int(x) for x in month_str.split("-", 1)]
    except Exception:
        sel_year, sel_month = today.year, today.month
        month_str = f"{sel_year}-{sel_month:02d}"

    records = Attendance.objects.filter(employee=employee, date__year=sel_year, date__month=sel_month).order_by("date")
    agg = records.aggregate(
        total_hours=Sum("working_hours"),
        total_late=Sum("late_minutes"),
        total_overtime=Sum("overtime_minutes"),
    )

    leave_form = LeaveRequestForm(request.POST or None)
    if request.method == "POST" and leave_form.is_valid():
        lv = leave_form.save(commit=False)
        lv.employee = employee
        lv.save()
        messages.success(request, "Your leave/WFH request has been submitted for approval.")
        return redirect("attendance:employee_summary")

    my_leaves = Leave.objects.filter(employee=employee).order_by("-created_at")[:10]
    summary = {
        "present": records.filter(status__in=[Attendance.Status.PRESENT, Attendance.Status.WFH]).count(),
        "late": records.filter(status=Attendance.Status.LATE).count(),
        "absent": records.filter(status=Attendance.Status.ABSENT).count(),
        "half_day": records.filter(status=Attendance.Status.HALF_DAY).count(),
        "leave": records.filter(status=Attendance.Status.LEAVE).count(),
        "total_hours": agg["total_hours"] or 0,
        "total_late_mins": agg["total_late"] or 0,
        "total_overtime_mins": agg["total_overtime"] or 0,
    }
    return render(
        request,
        "employee/summary.html",
        {
            "employee": employee,
            "month_str": month_str,
            "records": records,
            "summary": summary,
            "leave_form": leave_form,
            "my_leaves": my_leaves,
        },
    )
