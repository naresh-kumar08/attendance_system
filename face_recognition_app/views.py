import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import admin_permission_required
from attendance.audit import log_audit
from attendance.models import Attendance, AttendanceSettings, AuditLog, Holiday, Leave
from employees.models import Employee
from .engine import FaceRecognitionEngine
from .models import FaceEmbedding


@admin_permission_required("can_manage_employees")
def enroll_face_page(request, pk):
    employee = get_object_or_404(Employee.objects.select_related("department"), pk=pk)
    active_samples = employee.face_embeddings.filter(is_active=True).count()
    return render(
        request,
        "admin/face_enroll.html",
        {
            "employee": employee,
            "active_samples": active_samples,
            "is_reenroll": employee.face_registration_status != Employee.FaceStatus.NOT_REGISTERED,
        },
    )


@login_required
@require_POST
def api_detect_preview(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    image_data = payload.get("image", "")
    bgr = FaceRecognitionEngine.decode_base64_image(image_data)
    if bgr is None:
        return JsonResponse({"ok": False, "num_faces": 0, "error": "Invalid or empty camera frame."}, status=400)

    det = FaceRecognitionEngine.detect_single_face(bgr)
    h, w = bgr.shape[:2]
    return JsonResponse(
        {
            "ok": det.error == "",
            "num_faces": det.num_faces,
            "frame_width": w,
            "frame_height": h,
            "box": det.box,
            "landmarks": det.landmarks,
            "confidence": round(det.confidence, 3),
            "blur_score": round(det.blur_score, 1),
            "error": det.error,
        }
    )


@admin_permission_required("can_manage_employees")
@require_POST
def api_enroll_face(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    consent = bool(payload.get("consent", False))
    if not consent:
        return JsonResponse(
            {"ok": False, "error": "Explicit employee biometric consent is required before enrollment."},
            status=400,
        )

    frames_raw = payload.get("frames") or []
    if not isinstance(frames_raw, list) or len(frames_raw) < 3:
        return JsonResponse(
            {"ok": False, "error": "Please capture at least 3 clear face samples for reliable enrollment."},
            status=400,
        )

    embeddings = []
    qualities = []
    for idx, frame_b64 in enumerate(frames_raw[:7], start=1):
        bgr = FaceRecognitionEngine.decode_base64_image(frame_b64)
        if bgr is None:
            return JsonResponse({"ok": False, "error": f"Sample #{idx} could not be decoded."}, status=400)
        det = FaceRecognitionEngine.detect_single_face(bgr)
        if det.error:
            return JsonResponse({"ok": False, "error": f"Sample #{idx}: {det.error}"}, status=400)
        vec = FaceRecognitionEngine.extract_embedding(bgr, det.raw_face)
        embeddings.append(vec)
        qualities.append(round(det.confidence * min(1.0, det.blur_score / 120.0), 3))

    # Verify all captured samples belong to the same person
    base_vec = embeddings[0]
    for i, vec in enumerate(embeddings[1:], start=2):
        sim = FaceRecognitionEngine.cosine_similarity(base_vec, vec)
        if sim < 0.50:
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"Sample #{i} does not consistently match Sample #1 (similarity {sim:.2f}). Please ensure only the employee is in frame.",
                },
                status=400,
            )

    # Guard against enrolling a face that already matches a different active employee
    rules = AttendanceSettings.get_solo()
    mean_vec = sum(embeddings) / len(embeddings)
    other_templates = FaceEmbedding.objects.filter(
        is_active=True,
        employee__account_status=Employee.AccountStatus.ACTIVE,
    ).exclude(employee=employee).select_related("employee")

    for tmpl in other_templates:
        sim = FaceRecognitionEngine.cosine_similarity(mean_vec, tmpl.decrypt_vector())
        if sim >= max(rules.face_match_threshold + 0.08, 0.52):
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"This face closely matches already-registered employee {tmpl.employee.full_name} ({tmpl.employee.employee_id}).",
                },
                status=409,
            )

    was_registered = employee.face_registration_status != Employee.FaceStatus.NOT_REGISTERED
    with transaction.atomic():
        employee.face_embeddings.all().delete()
        for idx, (vec, qual) in enumerate(zip(embeddings, qualities), start=1):
            FaceEmbedding.objects.create(
                employee=employee,
                encrypted_embedding=FaceEmbedding.encrypt_vector(vec),
                embedding_dim=int(vec.shape[0]),
                model_name="SFace-2021dec",
                quality_score=qual,
                sample_index=idx,
                is_active=(employee.account_status == Employee.AccountStatus.ACTIVE),
            )
        employee.face_registration_status = Employee.FaceStatus.REGISTERED
        employee.biometric_consent = True
        employee.biometric_consent_at = timezone.now()
        employee.save(update_fields=["face_registration_status", "biometric_consent", "biometric_consent_at", "updated_at"])

        log_audit(
            request=request,
            action=AuditLog.Action.FACE_UPDATE if was_registered else AuditLog.Action.FACE_ENROLL,
            target_model="FaceEmbedding",
            target_id=employee.employee_id,
            new_value={"samples_stored": len(embeddings), "consent": True},
            description=f"{'Re-enrolled' if was_registered else 'Enrolled'} {len(embeddings)} encrypted face templates for {employee.full_name} ({employee.employee_id}).",
        )

    return JsonResponse(
        {
            "ok": True,
            "message": f"Successfully stored {len(embeddings)} encrypted face templates for {employee.full_name}.",
            "employee_id": employee.employee_id,
            "samples": len(embeddings),
        }
    )


@login_required
@require_POST
def api_mark_attendance(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON request body."}, status=400)

    frames_raw = payload.get("frames")
    if not frames_raw and payload.get("image"):
        frames_raw = [payload.get("image")]
    if not isinstance(frames_raw, list) or len(frames_raw) == 0:
        return JsonResponse({"ok": False, "error": "No camera frames received. Please enable camera access."}, status=400)

    frames_bgr = []
    detections = []
    for frame_b64 in frames_raw[:4]:
        bgr = FaceRecognitionEngine.decode_base64_image(frame_b64)
        if bgr is None:
            return JsonResponse({"ok": False, "error": "Camera frame could not be decoded."}, status=400)
        det = FaceRecognitionEngine.detect_single_face(bgr)
        if det.error:
            return JsonResponse({"ok": False, "error": det.error, "num_faces": det.num_faces}, status=400)
        frames_bgr.append(bgr)
        detections.append(det)

    rules = AttendanceSettings.get_solo()

    # Verify liveness / anti-spoofing
    if rules.require_liveness_challenge:
        liveness_ok, liveness_score, liveness_msg = FaceRecognitionEngine.verify_liveness(frames_bgr, detections)
        if not liveness_ok or liveness_score < rules.liveness_min_score:
            return JsonResponse(
                {
                    "ok": False,
                    "error": liveness_msg if not liveness_ok else f"Liveness score too low ({liveness_score:.2f}). Please face the live camera directly.",
                    "liveness_score": liveness_score,
                },
                status=400,
            )
    else:
        liveness_score = 1.0

    # Pick sharpest frame for recognition embedding
    best_idx = max(range(len(detections)), key=lambda i: detections[i].blur_score)
    query_vec = FaceRecognitionEngine.extract_embedding(frames_bgr[best_idx], detections[best_idx].raw_face)

    # Match against active encrypted biometric templates
    active_templates = FaceEmbedding.objects.filter(
        is_active=True,
        employee__account_status=Employee.AccountStatus.ACTIVE,
        employee__face_registration_status=Employee.FaceStatus.REGISTERED,
    ).select_related("employee", "employee__department")

    if not active_templates.exists():
        return JsonResponse(
            {"ok": False, "error": "No registered face profiles found in the system."},
            status=404,
        )

    scores_by_emp = {}
    emp_lookup = {}
    for tmpl in active_templates:
        sim = FaceRecognitionEngine.cosine_similarity(query_vec, tmpl.decrypt_vector())
        emp_pk = tmpl.employee_id
        emp_lookup[emp_pk] = tmpl.employee
        scores_by_emp.setdefault(emp_pk, []).append(sim)

    best_emp = None
    best_score = -1.0
    for emp_pk, sims in scores_by_emp.items():
        top_sims = sorted(sims, reverse=True)[:2]
        agg_score = sum(top_sims) / len(top_sims)
        if agg_score > best_score:
            best_score = agg_score
            best_emp = emp_lookup[emp_pk]

    if best_emp is None or best_score < rules.face_match_threshold:
        return JsonResponse(
            {
                "ok": False,
                "error": "Face not recognized. Unknown faces cannot mark attendance.",
                "confidence": round(max(0.0, best_score), 3),
            },
            status=403,
        )

    # If signed in as an Employee, enforce identity consistency (prevent buddy punching)
    if request.user.is_employee_role:
        user_emp = getattr(request.user, "employee_profile", None)
        if user_emp is None or user_emp.pk != best_emp.pk:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Identity mismatch: recognized face does not match your signed-in employee account.",
                },
                status=403,
            )

    now = timezone.localtime(timezone.now())
    today = now.date()

    # Check holiday / weekly off / approved leave
    holiday = Holiday.objects.filter(date=today, is_active=True).first()
    if holiday:
        return JsonResponse(
            {
                "ok": False,
                "error": f"Today ({today:%d %b %Y}) is marked as a holiday: {holiday.name}.",
            },
            status=400,
        )

    approved_leave = Leave.objects.filter(
        employee=best_emp,
        status=Leave.LeaveStatus.APPROVED,
        start_date__lte=today,
        end_date__gte=today,
    ).first()
    if approved_leave and approved_leave.leave_type != Leave.LeaveType.WFH:
        return JsonResponse(
            {
                "ok": False,
                "error": f"{best_emp.full_name} is on approved {approved_leave.get_leave_type_display()} today.",
            },
            status=400,
        )

    with transaction.atomic():
        record = Attendance.objects.select_for_update().filter(employee=best_emp, date=today).first()

        if record is None:
            try:
                record = Attendance(
                    employee=best_emp,
                    date=today,
                    check_in=now,
                    status=Attendance.Status.WFH if (approved_leave and approved_leave.leave_type == Leave.LeaveType.WFH) else Attendance.Status.PRESENT,
                    check_in_method=Attendance.Method.FACE,
                    recognition_confidence=round(best_score, 4),
                    liveness_score=round(liveness_score, 4),
                )
                record.recalculate_metrics(
                    rules=rules,
                    preserve_explicit_status=(record.status == Attendance.Status.WFH),
                )
                record.save()
                action_type = "CHECK_IN"
                log_audit(
                    request=request,
                    action=AuditLog.Action.CHECK_IN,
                    target_model="Attendance",
                    target_id=record.pk,
                    new_value={
                        "employee_id": best_emp.employee_id,
                        "date": str(today),
                        "check_in": now.isoformat(),
                        "status": record.status,
                    },
                    description=f"Face Check-In recorded for {best_emp.full_name} ({best_emp.employee_id}) at {now:%H:%M:%S}.",
                )
            except IntegrityError:
                return JsonResponse(
                    {"ok": False, "error": "Duplicate attendance detected for today."},
                    status=409,
                )

        elif record.check_in is None:
            record.check_in = now
            record.check_in_method = Attendance.Method.FACE
            record.recognition_confidence = round(best_score, 4)
            record.liveness_score = round(liveness_score, 4)
            if record.status == Attendance.Status.ABSENT:
                record.status = Attendance.Status.PRESENT
            record.recalculate_metrics(rules=rules)
            record.save()
            action_type = "CHECK_IN"
            log_audit(
                request=request,
                action=AuditLog.Action.CHECK_IN,
                target_model="Attendance",
                target_id=record.pk,
                new_value={
                    "employee_id": best_emp.employee_id,
                    "date": str(today),
                    "check_in": now.isoformat(),
                    "status": record.status,
                },
                description=f"Face Check-In recorded for {best_emp.full_name} ({best_emp.employee_id}) at {now:%H:%M:%S}.",
            )

        elif record.check_out is None:
            # Cooldown guard: prevent immediate double-scan right after check-in
            elapsed = now - timezone.localtime(record.check_in)
            if elapsed < timedelta(minutes=1):
                remaining_sec = max(1, int(60 - elapsed.total_seconds()))
                return JsonResponse(
                    {
                        "ok": False,
                        "error": f"{best_emp.full_name} already checked in at {timezone.localtime(record.check_in):%I:%M %p}. Please wait {remaining_sec}s before checking out.",
                        "already_checked_in": True,
                    },
                    status=409,
                )

            record.check_out = now
            record.check_out_method = Attendance.Method.FACE
            record.recognition_confidence = round(best_score, 4)
            record.liveness_score = round(liveness_score, 4)
            record.recalculate_metrics(rules=rules)
            record.save()
            action_type = "CHECK_OUT"
            log_audit(
                request=request,
                action=AuditLog.Action.CHECK_OUT,
                target_model="Attendance",
                target_id=record.pk,
                new_value={
                    "employee_id": best_emp.employee_id,
                    "date": str(today),
                    "check_out": now.isoformat(),
                    "working_hours": str(record.working_hours),
                    "status": record.status,
                },
                description=f"Face Check-Out recorded for {best_emp.full_name} ({best_emp.employee_id}) at {now:%H:%M:%S}.",
            )
        else:
            ci_str = timezone.localtime(record.check_in).strftime("%I:%M %p")
            co_str = timezone.localtime(record.check_out).strftime("%I:%M %p")
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"Attendance already completed for today (Check-In: {ci_str}, Check-Out: {co_str}). Duplicate attendance is prevented.",
                    "already_completed": True,
                },
                status=409,
            )

    return JsonResponse(
        {
            "ok": True,
            "message": "Attendance Marked Successfully!",
            "action": action_type,
            "action_label": "Check In" if action_type == "CHECK_IN" else "Check Out",
            "employee_name": best_emp.full_name,
            "employee_id": best_emp.employee_id,
            "department": best_emp.department.name if best_emp.department else "Unassigned",
            "date": today.strftime("%d %b %Y"),
            "time": now.strftime("%I:%M:%S %p"),
            "status": record.get_status_display(),
            "status_code": record.status,
            "working_hours": f"{record.working_hours} hrs",
            "late_minutes": record.late_minutes,
            "early_departure_minutes": record.early_departure_minutes,
            "overtime_minutes": record.overtime_minutes,
            "confidence": round(best_score * 100, 1),
            "liveness_score": round(liveness_score * 100, 1),
        }
    )
