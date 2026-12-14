import base64
from datetime import date, datetime, time, timedelta

import cv2
import numpy as np
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance, AttendanceSettings, AuditLog, Holiday
from departments.models import Department
from employees.models import Employee
from face_recognition_app.engine import FaceRecognitionEngine
from face_recognition_app.models import FaceEmbedding


class RBACAndSecurityTests(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Engineering", code="ENG")
        self.admin_user = User.objects.create_user(
            username="admin_test",
            password="StrongPassword!123",
            role=User.Role.ADMIN,
            is_superuser=True,
        )
        self.emp_user1 = User.objects.create_user(
            username="emp_one",
            password="StrongPassword!123",
            role=User.Role.EMPLOYEE,
        )
        self.emp_user2 = User.objects.create_user(
            username="emp_two",
            password="StrongPassword!123",
            role=User.Role.EMPLOYEE,
        )
        self.emp1 = Employee.objects.create(
            user=self.emp_user1,
            full_name="Alice One",
            email="alice@test.local",
            phone_number="9999999901",
            department=self.dept,
            designation="Engineer",
        )
        self.emp2 = Employee.objects.create(
            user=self.emp_user2,
            full_name="Bob Two",
            email="bob@test.local",
            phone_number="9999999902",
            department=self.dept,
            designation="Analyst",
        )

    def test_employee_blocked_from_admin_routes(self):
        client = Client()
        client.force_login(self.emp_user1)

        admin_urls = [
            reverse("attendance:admin_dashboard"),
            reverse("employees:list"),
            reverse("employees:create"),
            reverse("attendance:manual_create"),
            reverse("attendance:settings"),
            reverse("accounts:admin_account_list"),
            reverse("reports:dashboard"),
            reverse("reports:export", args=["csv"]),
        ]
        for url in admin_urls:
            resp = client.get(url)
            self.assertIn(resp.status_code, (302, 403), f"Expected 302/403 for employee accessing {url}, got {resp.status_code}")

    def test_employee_only_sees_own_attendance_history(self):
        today = timezone.localdate()
        Attendance.objects.create(employee=self.emp1, date=today, status=Attendance.Status.PRESENT)
        Attendance.objects.create(employee=self.emp2, date=today, status=Attendance.Status.LATE, remarks="SecretBobNote")

        client = Client()
        client.force_login(self.emp_user1)
        resp = client.get(reverse("attendance:employee_history"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "Bob Two")
        self.assertNotContains(resp, self.emp2.employee_id)

    def test_unauthenticated_face_api_blocked(self):
        client = Client()
        resp = client.post(reverse("face_recognition_app:api_mark_attendance"), data="{}", content_type="application/json")
        self.assertEqual(resp.status_code, 302)

    def test_biometric_embedding_encryption_roundtrip(self):
        vec = np.linspace(-1.0, 1.0, 128, dtype=np.float32)
        encrypted = FaceEmbedding.encrypt_vector(vec)
        self.assertNotIn(b"-1.0", encrypted)
        tmpl = FaceEmbedding.objects.create(employee=self.emp1, encrypted_embedding=encrypted)
        restored = tmpl.decrypt_vector()
        self.assertTrue(np.allclose(vec, restored, atol=1e-5))


class AttendanceLogicAndAuditTests(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Operations", code="OPS")
        self.admin_user = User.objects.create_user(
            username="ops_admin",
            password="StrongPassword!123",
            role=User.Role.ADMIN,
            is_superuser=True,
        )
        self.emp = Employee.objects.create(
            full_name="Charlie Ops",
            email="charlie@test.local",
            phone_number="9999999903",
            department=self.dept,
            designation="Lead",
        )
        self.rules = AttendanceSettings.get_solo()
        self.rules.office_start_time = time(9, 30)
        self.rules.office_end_time = time(18, 30)
        self.rules.grace_period_minutes = 15
        self.rules.overtime_threshold_hours = 8.5
        self.rules.full_day_threshold_hours = 8.0
        self.rules.save()

    def test_unique_daily_attendance_constraint(self):
        d = date(2026, 12, 1)
        Attendance.objects.create(employee=self.emp, date=d, status=Attendance.Status.PRESENT)
        with self.assertRaises(IntegrityError):
            Attendance.objects.create(employee=self.emp, date=d, status=Attendance.Status.LATE)

    def test_late_working_hours_early_exit_and_overtime_calculation(self):
        tz = timezone.get_current_timezone()
        d = date(2026, 12, 1)
        # Arrives at 10:00 (30 mins late, past 9:45 grace), leaves at 19:30 (9.5 hours -> 90m OT)
        rec = Attendance(
            employee=self.emp,
            date=d,
            check_in=timezone.make_aware(datetime.combine(d, time(10, 0)), tz),
            check_out=timezone.make_aware(datetime.combine(d, time(19, 30)), tz),
            status=Attendance.Status.PRESENT,
        )
        rec.recalculate_metrics(self.rules)
        self.assertEqual(rec.status, Attendance.Status.LATE)
        self.assertEqual(rec.late_minutes, 30)
        self.assertEqual(float(rec.working_hours), 9.5)
        self.assertEqual(rec.early_departure_minutes, 0)
        self.assertEqual(rec.overtime_minutes, 90)

        # Early departure check
        rec2 = Attendance(
            employee=self.emp,
            date=date(2026, 12, 2),
            check_in=timezone.make_aware(datetime.combine(date(2026, 12, 2), time(9, 25)), tz),
            check_out=timezone.make_aware(datetime.combine(date(2026, 12, 2), time(17, 30)), tz),
            status=Attendance.Status.PRESENT,
        )
        rec2.recalculate_metrics(self.rules)
        self.assertEqual(rec2.status, Attendance.Status.PRESENT)
        self.assertEqual(rec2.late_minutes, 0)
        self.assertEqual(rec2.early_departure_minutes, 60)

    def test_admin_edit_and_delete_creates_audit_logs(self):
        d = date(2026, 12, 1)
        rec = Attendance.objects.create(employee=self.emp, date=d, status=Attendance.Status.ABSENT)

        client = Client()
        client.force_login(self.admin_user)
        edit_resp = client.post(
            reverse("attendance:edit", args=[rec.pk]),
            {
                "check_in_time": "09:25",
                "check_out_time": "18:35",
                "status": Attendance.Status.PRESENT,
                "remarks": "Biometric scanner offline",
            },
        )
        self.assertEqual(edit_resp.status_code, 302)
        rec.refresh_from_db()
        self.assertEqual(rec.status, Attendance.Status.PRESENT)
        edit_log = AuditLog.objects.filter(action=AuditLog.Action.UPDATE, target_model="Attendance").first()
        self.assertIsNotNone(edit_log)
        self.assertEqual(edit_log.previous_value["status"], "ABSENT")
        self.assertEqual(edit_log.new_value["status"], "PRESENT")

        del_resp = client.post(reverse("attendance:delete", args=[rec.pk]))
        self.assertEqual(del_resp.status_code, 302)
        self.assertFalse(Attendance.objects.filter(pk=rec.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DELETE, target_model="Attendance").exists())

    def test_report_exports_csv_excel_pdf(self):
        Attendance.objects.create(employee=self.emp, date=timezone.localdate(), status=Attendance.Status.PRESENT)
        client = Client()
        client.force_login(self.admin_user)

        for fmt, expected_ct in [
            ("csv", "text/csv"),
            ("excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("pdf", "application/pdf"),
        ]:
            resp = client.get(reverse("reports:export", args=[fmt]) + "?report_type=daily")
            self.assertEqual(resp.status_code, 200)
            self.assertIn(expected_ct, resp["Content-Type"])
            self.assertGreater(len(resp.content), 100)


class FaceEngineTests(TestCase):
    def test_invalid_frame_rejected(self):
        self.assertIsNone(FaceRecognitionEngine.decode_base64_image("not-valid-base64"))
        blank = np.zeros((240, 320, 3), dtype=np.uint8)
        det = FaceRecognitionEngine.detect_single_face(blank)
        self.assertEqual(det.num_faces, 0)
        self.assertNotEqual(det.error, "")

    def test_static_identical_frames_fail_liveness(self):
        # Create two identical synthetic frames with a fake detection box
        img = np.full((240, 320, 3), 128, dtype=np.uint8)
        from face_recognition_app.engine import FaceDetectionResult
        det = FaceDetectionResult(
            num_faces=1,
            box=[80, 60, 120, 120],
            landmarks=[[110, 100], [150, 100], [130, 120], [115, 145], [145, 145]],
            confidence=0.95,
            raw_face=None,
            blur_score=80.0,
            brightness=128.0,
        )
        passed, score, reason = FaceRecognitionEngine.verify_liveness([img, img.copy()], [det, det])
        self.assertFalse(passed)
        self.assertIn("static image", reason.lower())


class PageRenderSmokeTests(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Engineering", code="ENG")
        self.admin_user = User.objects.create_user(
            username="smoke_admin",
            password="StrongPassword!123",
            role=User.Role.ADMIN,
            is_superuser=True,
        )
        self.emp_user = User.objects.create_user(
            username="smoke_emp",
            password="StrongPassword!123",
            role=User.Role.EMPLOYEE,
        )
        self.emp = Employee.objects.create(
            user=self.emp_user,
            full_name="Smoke Employee",
            email="smoke@test.local",
            phone_number="9999999900",
            department=self.dept,
            designation="Developer",
        )
        self.att = Attendance.objects.create(employee=self.emp, date=timezone.localdate(), status=Attendance.Status.PRESENT)

    def test_all_admin_pages_render_200(self):
        client = Client()
        client.force_login(self.admin_user)
        urls = [
            reverse("attendance:admin_dashboard"),
            reverse("attendance:kiosk"),
            reverse("employees:list"),
            reverse("employees:create"),
            reverse("employees:detail", args=[self.emp.pk]),
            reverse("employees:edit", args=[self.emp.pk]),
            reverse("face_recognition_app:enroll_face_page", args=[self.emp.pk]),
            reverse("departments:list"),
            reverse("attendance:history"),
            reverse("attendance:manual_create"),
            reverse("attendance:edit", args=[self.att.pk]),
            reverse("attendance:status_board", args=["present"]),
            reverse("attendance:status_board", args=["absent"]),
            reverse("attendance:status_board", args=["late"]),
            reverse("attendance:status_board", args=["early"]),
            reverse("attendance:settings"),
            reverse("attendance:holidays"),
            reverse("attendance:leaves"),
            reverse("attendance:activity_logs"),
            reverse("reports:dashboard"),
            reverse("accounts:admin_account_list"),
            reverse("accounts:admin_account_create"),
            reverse("accounts:change_password"),
        ]
        for url in urls:
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, f"Admin page failed: {url} -> {resp.status_code}")

    def test_all_employee_pages_render_200(self):
        client = Client()
        client.force_login(self.emp_user)
        urls = [
            reverse("attendance:employee_attendance"),
            reverse("attendance:employee_history"),
            reverse("attendance:employee_summary"),
            reverse("accounts:change_password"),
        ]
        for url in urls:
            resp = client.get(url)
            self.assertEqual(resp.status_code, 200, f"Employee page failed: {url} -> {resp.status_code}")

