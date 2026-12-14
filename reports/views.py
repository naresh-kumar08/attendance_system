import csv
import io
import json
from datetime import date, timedelta

from django.db.models import Avg, Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from accounts.decorators import admin_permission_required, admin_required
from attendance.audit import log_audit
from attendance.models import Attendance, AttendanceSettings, AuditLog, Holiday, Leave
from departments.models import Department
from employees.models import Employee


def _build_report_dataset(request):
    today = timezone.localdate()
    report_type = request.GET.get("report_type", "daily")
    dept_id = request.GET.get("department", "").strip()
    emp_id = request.GET.get("employee", "").strip()
    date_from_str = request.GET.get("date_from", "").strip()
    date_to_str = request.GET.get("date_to", "").strip()

    # Determine date window by report_type when explicit dates aren't overridden
    if date_from_str and date_to_str:
        try:
            start_d = date.fromisoformat(date_from_str)
            end_d = date.fromisoformat(date_to_str)
        except ValueError:
            start_d = end_d = today
    elif report_type == "weekly":
        start_d = today - timedelta(days=6)
        end_d = today
    elif report_type == "monthly":
        start_d = today.replace(day=1)
        end_d = today
    elif report_type in ("employee", "department", "working_hours", "late", "absent"):
        start_d = today.replace(day=1)
        end_d = today
    else:
        start_d = end_d = today

    if end_d < start_d:
        start_d, end_d = end_d, start_d

    base_qs = Attendance.objects.select_related("employee", "employee__department").filter(
        date__range=(start_d, end_d)
    )
    if dept_id:
        base_qs = base_qs.filter(employee__department_id=dept_id)
    if emp_id:
        base_qs = base_qs.filter(employee_id=emp_id)

    tz = timezone.get_current_timezone()

    if report_type == "late":
        records = base_qs.filter(Q(status=Attendance.Status.LATE) | Q(late_minutes__gt=0)).order_by("-date", "-late_minutes")
        headers = ["Employee ID", "Employee Name", "Department", "Date", "Check In", "Late (mins)", "Status"]
        rows = [
            [
                r.employee.employee_id,
                r.employee.full_name,
                r.employee.department.name if r.employee.department else "-",
                r.date.strftime("%Y-%m-%d"),
                timezone.localtime(r.check_in, tz).strftime("%I:%M %p") if r.check_in else "-",
                r.late_minutes,
                r.get_status_display(),
            ]
            for r in records
        ]
        title = "Late Arrival Report"

    elif report_type == "absent":
        # Combine explicit ABSENT records + unmarked active employees on working days in range
        active_emps = Employee.objects.filter(account_status=Employee.AccountStatus.ACTIVE).select_related("department")
        if dept_id:
            active_emps = active_emps.filter(department_id=dept_id)
        if emp_id:
            active_emps = active_emps.filter(id=emp_id)

        rules = AttendanceSettings.get_solo()
        holidays = set(Holiday.objects.filter(date__range=(start_d, end_d), is_active=True).values_list("date", flat=True))
        existing_pairs = set(base_qs.values_list("employee_id", "date"))
        explicit_absent = {
            (r.employee_id, r.date): r
            for r in base_qs.filter(status=Attendance.Status.ABSENT)
        }
        approved_leaves = list(
            Leave.objects.filter(
                status=Leave.LeaveStatus.APPROVED,
                start_date__lte=end_d,
                end_date__gte=start_d,
            ).values_list("employee_id", "start_date", "end_date")
        )

        def on_leave(e_id, d):
            return any(le == e_id and ls <= d <= l_end for le, ls, l_end in approved_leaves)

        headers = ["Employee ID", "Employee Name", "Department", "Designation", "Date", "Type"]
        rows = []
        cur = start_d
        # Cap scan to 60 days for safety
        day_limit = 0
        while cur <= end_d and day_limit < 60:
            if not rules.is_weekly_off(cur) and cur not in holidays:
                for emp in active_emps:
                    if (emp.id, cur) in explicit_absent:
                        rows.append([emp.employee_id, emp.full_name, emp.department.name if emp.department else "-", emp.designation, cur.strftime("%Y-%m-%d"), "Marked Absent"])
                    elif (emp.id, cur) not in existing_pairs and not on_leave(emp.id, cur):
                        rows.append([emp.employee_id, emp.full_name, emp.department.name if emp.department else "-", emp.designation, cur.strftime("%Y-%m-%d"), "Unmarked / Absent"])
            cur += timedelta(days=1)
            day_limit += 1
        title = "Absent Employee Report"

    elif report_type == "employee":
        emps = Employee.objects.filter(account_status=Employee.AccountStatus.ACTIVE).select_related("department")
        if dept_id:
            emps = emps.filter(department_id=dept_id)
        if emp_id:
            emps = emps.filter(id=emp_id)

        headers = ["Employee ID", "Employee Name", "Department", "Present", "Late", "Absent", "Half Day", "Leave", "Total Hours", "Overtime (mins)"]
        rows = []
        for emp in emps:
            emp_recs = base_qs.filter(employee=emp)
            agg = emp_recs.aggregate(hrs=Sum("working_hours"), ot=Sum("overtime_minutes"))
            rows.append([
                emp.employee_id,
                emp.full_name,
                emp.department.name if emp.department else "-",
                emp_recs.filter(status__in=[Attendance.Status.PRESENT, Attendance.Status.WFH]).count(),
                emp_recs.filter(status=Attendance.Status.LATE).count(),
                emp_recs.filter(status=Attendance.Status.ABSENT).count(),
                emp_recs.filter(status=Attendance.Status.HALF_DAY).count(),
                emp_recs.filter(status=Attendance.Status.LEAVE).count(),
                f"{agg['hrs'] or 0:.2f}",
                agg["ot"] or 0,
            ])
        title = "Employee-wise Attendance Report"

    elif report_type == "department":
        depts = Department.objects.filter(is_active=True)
        if dept_id:
            depts = depts.filter(id=dept_id)
        headers = ["Dept Code", "Department", "Active Staff", "Present", "Late", "Absent", "Leave", "Avg Hours"]
        rows = []
        for dept in depts:
            dept_recs = base_qs.filter(employee__department=dept)
            avg_h = dept_recs.aggregate(a=Avg("working_hours"))["a"] or 0
            rows.append([
                dept.code,
                dept.name,
                dept.employees.filter(account_status=Employee.AccountStatus.ACTIVE).count(),
                dept_recs.filter(status__in=[Attendance.Status.PRESENT, Attendance.Status.WFH]).count(),
                dept_recs.filter(status=Attendance.Status.LATE).count(),
                dept_recs.filter(status=Attendance.Status.ABSENT).count(),
                dept_recs.filter(status=Attendance.Status.LEAVE).count(),
                f"{float(avg_h):.2f}",
            ])
        title = "Department-wise Attendance Report"

    elif report_type == "working_hours":
        records = base_qs.order_by("-date", "employee__full_name")
        headers = ["Employee ID", "Employee Name", "Department", "Date", "Check In", "Check Out", "Hours", "Early Exit (m)", "Overtime (m)"]
        rows = [
            [
                r.employee.employee_id,
                r.employee.full_name,
                r.employee.department.name if r.employee.department else "-",
                r.date.strftime("%Y-%m-%d"),
                timezone.localtime(r.check_in, tz).strftime("%I:%M %p") if r.check_in else "-",
                timezone.localtime(r.check_out, tz).strftime("%I:%M %p") if r.check_out else "-",
                f"{r.working_hours:.2f}",
                r.early_departure_minutes,
                r.overtime_minutes,
            ]
            for r in records
        ]
        title = "Working Hours Report"

    else:
        # Daily / Weekly / Monthly detailed attendance rows
        title_map = {
            "daily": "Daily Attendance Report",
            "weekly": "Weekly Attendance Report",
            "monthly": "Monthly Attendance Report",
        }
        title = title_map.get(report_type, "Attendance Report")
        records = base_qs.order_by("-date", "employee__full_name")
        headers = ["Employee ID", "Employee Name", "Department", "Date", "Check In", "Check Out", "Hours", "Late (m)", "Status"]
        rows = [
            [
                r.employee.employee_id,
                r.employee.full_name,
                r.employee.department.name if r.employee.department else "-",
                r.date.strftime("%Y-%m-%d"),
                timezone.localtime(r.check_in, tz).strftime("%I:%M %p") if r.check_in else "-",
                timezone.localtime(r.check_out, tz).strftime("%I:%M %p") if r.check_out else "-",
                f"{r.working_hours:.2f}",
                r.late_minutes,
                r.get_status_display(),
            ]
            for r in records
        ]

    return {
        "report_type": report_type,
        "title": title,
        "start_date": start_d,
        "end_date": end_d,
        "dept_id": dept_id,
        "emp_id": emp_id,
        "headers": headers,
        "rows": rows,
        "base_qs": base_qs,
    }


@admin_required
def reports_dashboard(request):
    dataset = _build_report_dataset(request)
    base_qs = dataset["base_qs"]

    # Analytics summary for charts on the Reports & Analytics page
    status_counts = {
        "Present": base_qs.filter(status=Attendance.Status.PRESENT).count(),
        "Late": base_qs.filter(status=Attendance.Status.LATE).count(),
        "Absent": base_qs.filter(status=Attendance.Status.ABSENT).count(),
        "Half Day": base_qs.filter(status=Attendance.Status.HALF_DAY).count(),
        "Leave": base_qs.filter(status=Attendance.Status.LEAVE).count(),
        "WFH": base_qs.filter(status=Attendance.Status.WFH).count(),
    }
    dept_hours_qs = (
        base_qs.values("employee__department__name")
        .annotate(avg_hrs=Avg("working_hours"), total_recs=Count("id"))
        .order_by("employee__department__name")
    )
    analytics_json = json.dumps(
        {
            "status_labels": list(status_counts.keys()),
            "status_values": list(status_counts.values()),
            "dept_labels": [d["employee__department__name"] or "Unassigned" for d in dept_hours_qs],
            "dept_avg_hours": [round(float(d["avg_hrs"] or 0), 2) for d in dept_hours_qs],
        }
    )

    report_types = [
        ("daily", "Daily Attendance"),
        ("weekly", "Weekly Attendance"),
        ("monthly", "Monthly Attendance"),
        ("employee", "Employee-wise Attendance"),
        ("department", "Department-wise Attendance"),
        ("late", "Late Arrival Report"),
        ("absent", "Absent Employee Report"),
        ("working_hours", "Working Hours Report"),
    ]

    return render(
        request,
        "admin/reports.html",
        {
            "report_types": report_types,
            "report_type": dataset["report_type"],
            "report_title": dataset["title"],
            "date_from": dataset["start_date"].isoformat(),
            "date_to": dataset["end_date"].isoformat(),
            "dept_id": dataset["dept_id"],
            "emp_id": dataset["emp_id"],
            "headers": dataset["headers"],
            "rows": dataset["rows"][:250],
            "total_rows": len(dataset["rows"]),
            "departments": Department.objects.filter(is_active=True),
            "employees": Employee.objects.filter(account_status=Employee.AccountStatus.ACTIVE).order_by("full_name"),
            "analytics_json": analytics_json,
        },
    )


@admin_permission_required("can_export_reports")
def export_report(request, fmt):
    dataset = _build_report_dataset(request)
    headers = dataset["headers"]
    rows = dataset["rows"]
    title = dataset["title"]
    date_tag = f"{dataset['start_date']}_to_{dataset['end_date']}"
    filename_base = f"{dataset['report_type']}_report_{date_tag}"

    log_audit(
        request=request,
        action=AuditLog.Action.EXPORT,
        target_model="Report",
        target_id=dataset["report_type"],
        new_value={"format": fmt, "rows": len(rows), "range": date_tag},
        description=f"Exported {title} ({len(rows)} rows) as {fmt.upper()}.",
    )

    if fmt == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename_base}.csv"'
        writer = csv.writer(response)
        writer.writerow([title, f"{dataset['start_date']} to {dataset['end_date']}"])
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return response

    if fmt == "excel":
        wb = Workbook()
        ws = wb.active
        ws.title = "Attendance Report"

        ws.append([title])
        ws.append([f"Period: {dataset['start_date']} to {dataset['end_date']}"])
        ws.append([])
        ws.append(headers)

        header_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        ws["A1"].font = Font(bold=True, size=14, color="0F172A")
        for cell in ws[4]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")

        for row in rows:
            ws.append(row)

        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 34)

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        response = HttpResponse(
            buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename_base}.xlsx"'
        return response

    if fmt == "pdf":
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=28, bottomMargin=24)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"<b>{title}</b>", styles["Title"]),
            Paragraph(
                f"Period: {dataset['start_date']} to {dataset['end_date']} | Generated: {timezone.localtime():%Y-%m-%d %H:%M}",
                styles["Normal"],
            ),
            Spacer(1, 14),
        ]

        table_data = [headers] + [[str(c) for c in row] for row in rows[:500]]
        table = Table(table_data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 9),
                    ("FONTSIZE", (0, 1), (-1, -1), 8),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(table)
        doc.build(elements)
        buf.seek(0)
        response = HttpResponse(buf.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename_base}.pdf"'
        return response

    return HttpResponse("Unsupported export format.", status=400)
