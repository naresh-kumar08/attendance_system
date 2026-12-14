from datetime import datetime, time, timedelta
import random

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance, AttendanceSettings, AuditLog, Holiday, Leave
from departments.models import Department
from employees.models import Employee


class Command(BaseCommand):
    help = "Seed development admin, departments, sample employees, holidays, and 14 days of attendance data."

    @transaction.atomic
    def handle(self, *args, **options):
        # 1. Default Superadmin account
        admin_user, created = User.objects.get_or_create(
            username="admin",
            defaults={
                "email": "admin@pulseface.local",
                "first_name": "System",
                "last_name": "Administrator",
                "role": User.Role.ADMIN,
                "is_staff": True,
                "is_superuser": True,
                "can_manage_employees": True,
                "can_edit_attendance": True,
                "can_manage_settings": True,
                "can_manage_admins": True,
                "can_export_reports": True,
            },
        )
        if created:
            admin_user.set_password("Admin@12345")
            admin_user.save()
            self.stdout.write(self.style.SUCCESS("Created default admin: admin / Admin@12345"))
        else:
            self.stdout.write("Admin user 'admin' already exists.")

        # 2. Default Settings
        rules = AttendanceSettings.get_solo()

        # 3. Departments
        dept_defs = [
            ("ENG", "Engineering", "Core software, AI, and platform engineering"),
            ("PRD", "Product & Design", "Product management and UI/UX design"),
            ("HR", "Human Resources", "People operations and talent management"),
            ("FIN", "Finance & Ops", "Accounting, compliance, and office operations"),
            ("SLS", "Sales & Marketing", "Enterprise growth and customer success"),
        ]
        departments = {}
        for code, name, desc in dept_defs:
            dept, _ = Department.objects.get_or_create(code=code, defaults={"name": name, "description": desc})
            departments[code] = dept

        # 4. Sample Employees (development only)
        sample_emps = [
            ("Aarav Sharma", "aarav.sharma@pulseface.local", "+91 9820100001", "ENG", "Senior Python Developer", "emp001"),
            ("Priya Nair", "priya.nair@pulseface.local", "+91 9820100002", "PRD", "Lead UI/UX Designer", "emp002"),
            ("Rohan Verma", "rohan.verma@pulseface.local", "+91 9820100003", "ENG", "ML & Computer Vision Engineer", "emp003"),
            ("Ananya Iyer", "ananya.iyer@pulseface.local", "+91 9820100004", "HR", "HR Business Partner", "emp004"),
            ("Vikram Patel", "vikram.patel@pulseface.local", "+91 9820100005", "FIN", "Finance Controller", "emp005"),
            ("Sneha Kulkarni", "sneha.kulkarni@pulseface.local", "+91 9820100006", "SLS", "Enterprise Account Executive", "emp006"),
        ]
        employees = []
        today = timezone.localdate()
        for idx, (full_name, email, phone, dept_code, designation, uname) in enumerate(sample_emps, start=1):
            emp = Employee.objects.filter(email=email).first()
            if emp is None:
                user, u_created = User.objects.get_or_create(
                    username=uname,
                    defaults={
                        "email": email,
                        "first_name": full_name.split()[0],
                        "last_name": full_name.split()[-1],
                        "role": User.Role.EMPLOYEE,
                    },
                )
                if u_created:
                    user.set_password("Employee@123")
                    user.save()
                emp = Employee.objects.create(
                    user=user,
                    full_name=full_name,
                    email=email,
                    phone_number=phone,
                    department=departments[dept_code],
                    designation=designation,
                    joining_date=today - timedelta(days=90 + idx * 15),
                    account_status=Employee.AccountStatus.ACTIVE,
                )
            employees.append(emp)

        # 5. Holidays
        Holiday.objects.get_or_create(
            date=today + timedelta(days=23),
            defaults={"name": "Christmas Day", "holiday_type": Holiday.HolidayType.PUBLIC, "description": "Annual public holiday"},
        )

        # 6. Historical sample attendance for past 14 days (excluding today so live testing stays clean!)
        tz = timezone.get_current_timezone()
        rng = random.Random(42)
        for day_offset in range(14, 0, -1):
            d = today - timedelta(days=day_offset)
            if rules.is_weekly_off(d):
                continue
            for emp in employees:
                if Attendance.objects.filter(employee=emp, date=d).exists():
                    continue
                roll = rng.random()
                if roll < 0.08:
                    Attendance.objects.create(employee=emp, date=d, status=Attendance.Status.ABSENT)
                elif roll < 0.14:
                    Attendance.objects.create(employee=emp, date=d, status=Attendance.Status.LEAVE, remarks="Approved leave")
                else:
                    late_shift = rng.choice([0, 5, 10, 22, 35]) if roll < 0.35 else rng.randint(-10, 10)
                    ci_dt = timezone.make_aware(datetime.combine(d, time(9, 30)), tz) + timedelta(minutes=late_shift)
                    co_dt = ci_dt + timedelta(hours=rng.uniform(7.5, 9.2))
                    rec = Attendance(
                        employee=emp,
                        date=d,
                        check_in=ci_dt,
                        check_out=co_dt,
                        status=Attendance.Status.PRESENT,
                        check_in_method=Attendance.Method.FACE,
                        check_out_method=Attendance.Method.FACE,
                        recognition_confidence=round(rng.uniform(0.55, 0.78), 3),
                        liveness_score=round(rng.uniform(0.68, 0.92), 3),
                    )
                    rec.recalculate_metrics(rules=rules)
                    rec.save()

        AuditLog.objects.get_or_create(
            actor=admin_user,
            actor_username=admin_user.username,
            action=AuditLog.Action.CREATE,
            target_model="SystemSeed",
            target_id="dev-seed",
            description="Initialized development seed data (admin, departments, sample employees, and 14-day history).",
        )
        self.stdout.write(self.style.SUCCESS("Development seed data is ready!"))
