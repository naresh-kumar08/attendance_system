import base64
import threading
from dataclasses import dataclass
from typing import List, Optional, Tuple

import cv2
import numpy as np
from django.conf import settings


@dataclass
class FaceDetectionResult:
    num_faces: int
    box: Optional[List[int]]  # [x, y, w, h]
    landmarks: Optional[List[List[float]]]  # 5 points [[x,y], ...]
    confidence: float
    raw_face: Optional[np.ndarray]
    blur_score: float
    brightness: float
    error: str = ""


class FaceRecognitionEngine:
    """
    Thread-safe OpenCV YuNet + SFace engine for face detection,
    128-D embedding extraction, cosine matching, and anti-spoofing liveness checks.
    """

    _lock = threading.Lock()
    _detector = None
    _recognizer = None

    @classmethod
    def _ensure_models(cls):
        if cls._detector is None:
            yunet_path = str(settings.YUNET_MODEL_PATH)
            cls._detector = cv2.FaceDetectorYN.create(
                yunet_path,
                "",
                (320, 320),
                score_threshold=0.72,
                nms_threshold=0.3,
                top_k=5000,
            )
        if cls._recognizer is None:
            sface_path = str(settings.SFACE_MODEL_PATH)
            cls._recognizer = cv2.FaceRecognizerSF.create(sface_path, "")

    @staticmethod
    def decode_base64_image(data_url: str) -> Optional[np.ndarray]:
        if not data_url or not isinstance(data_url, str):
            return None
        try:
            payload = data_url.split(",", 1)[1] if "," in data_url else data_url
            img_bytes = base64.b64decode(payload, validate=False)
            arr = np.frombuffer(img_bytes, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is None or bgr.size == 0:
                return None
            h, w = bgr.shape[:2]
            if w < 120 or h < 120:
                return None
            return bgr
        except Exception:
            return None

    @classmethod
    def detect_single_face(cls, bgr: np.ndarray) -> FaceDetectionResult:
        cls._ensure_models()
        h, w = bgr.shape[:2]
        with cls._lock:
            cls._detector.setInputSize((w, h))
            _, faces = cls._detector.detect(bgr)

        if faces is None or len(faces) == 0:
            return FaceDetectionResult(
                num_faces=0,
                box=None,
                landmarks=None,
                confidence=0.0,
                raw_face=None,
                blur_score=0.0,
                brightness=0.0,
                error="No face detected. Please face the camera in good lighting.",
            )

        # Filter confident detections
        valid_faces = [f for f in faces if float(f[14]) >= 0.72 and int(f[2]) >= 45 and int(f[3]) >= 45]
        if len(valid_faces) == 0:
            return FaceDetectionResult(
                num_faces=0,
                box=None,
                landmarks=None,
                confidence=0.0,
                raw_face=None,
                blur_score=0.0,
                brightness=0.0,
                error="Face is too small or unclear. Please move closer to the camera.",
            )

        if len(valid_faces) > 1:
            return FaceDetectionResult(
                num_faces=len(valid_faces),
                box=None,
                landmarks=None,
                confidence=0.0,
                raw_face=None,
                blur_score=0.0,
                brightness=0.0,
                error=f"Multiple faces detected ({len(valid_faces)}). Only one person may stand in front of the camera.",
            )

        face = valid_faces[0]
        x, y, bw, bh = [int(v) for v in face[:4]]
        x1, y1 = max(0, x), max(0, y)
        x2, y2 = min(w, x + bw), min(h, y + bh)
        roi = bgr[y1:y2, x1:x2]
        if roi.size == 0:
            return FaceDetectionResult(
                num_faces=0,
                box=None,
                landmarks=None,
                confidence=0.0,
                raw_face=None,
                blur_score=0.0,
                brightness=0.0,
                error="Face crop out of frame bounds. Please center your face.",
            )

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        brightness = float(np.mean(gray))
        landmarks = [
            [float(face[4]), float(face[5])],
            [float(face[6]), float(face[7])],
            [float(face[8]), float(face[9])],
            [float(face[10]), float(face[11])],
            [float(face[12]), float(face[13])],
        ]
        confidence = float(face[14])

        if brightness < 35:
            return FaceDetectionResult(
                num_faces=1,
                box=[x1, y1, x2 - x1, y2 - y1],
                landmarks=landmarks,
                confidence=confidence,
                raw_face=face,
                blur_score=blur_score,
                brightness=brightness,
                error="Image is too dark. Please ensure proper lighting.",
            )
        if brightness > 240:
            return FaceDetectionResult(
                num_faces=1,
                box=[x1, y1, x2 - x1, y2 - y1],
                landmarks=landmarks,
                confidence=confidence,
                raw_face=face,
                blur_score=blur_score,
                brightness=brightness,
                error="Image is overexposed. Reduce direct glare behind or in front of you.",
            )
        if blur_score < 22.0:
            return FaceDetectionResult(
                num_faces=1,
                box=[x1, y1, x2 - x1, y2 - y1],
                landmarks=landmarks,
                confidence=confidence,
                raw_face=face,
                blur_score=blur_score,
                brightness=brightness,
                error="Face image is blurry. Hold steady for a moment.",
            )

        return FaceDetectionResult(
            num_faces=1,
            box=[x1, y1, x2 - x1, y2 - y1],
            landmarks=landmarks,
            confidence=confidence,
            raw_face=face,
            blur_score=blur_score,
            brightness=brightness,
        )

    @classmethod
    def extract_embedding(cls, bgr: np.ndarray, raw_face: np.ndarray) -> np.ndarray:
        cls._ensure_models()
        with cls._lock:
            aligned = cls._recognizer.alignCrop(bgr, raw_face)
            feat = cls._recognizer.feature(aligned)
        vec = np.asarray(feat, dtype=np.float32).flatten()
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec

    @staticmethod
    def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
        a = np.asarray(vec_a, dtype=np.float32).flatten()
        b = np.asarray(vec_b, dtype=np.float32).flatten()
        denom = float(np.linalg.norm(a) * np.linalg.norm(b))
        if denom == 0.0:
            return 0.0
        return float(np.dot(a, b) / denom)

    @classmethod
    def verify_liveness(
        cls,
        frames_bgr: List[np.ndarray],
        detections: List[FaceDetectionResult],
    ) -> Tuple[bool, float, str]:
        """
        Multi-signal passive + temporal anti-spoofing verification:
        1. Skin color distribution in YCrCb inside face ROI.
        2. Texture & sharpness vs flat/compressed screen/print artifacts.
        3. Screen moire / periodic FFT spike penalty & specular glare check.
        4. Temporal pixel & landmark micro-motion across sequential burst frames
           (rejects frozen static photos/screens).
        """
        if not frames_bgr or not detections:
            return False, 0.0, "No frames supplied for liveness check."

        primary_bgr = frames_bgr[-1]
        primary_det = detections[-1]
        x, y, w, h = primary_det.box
        roi = primary_bgr[y : y + h, x : x + w]
        if roi.size == 0:
            return False, 0.0, "Invalid face region for liveness verification."

        # 1. YCrCb skin-tone ratio
        ycrcb = cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb)
        cr = ycrcb[:, :, 1]
        cb = ycrcb[:, :, 2]
        skin_mask = (cr >= 130) & (cr <= 178) & (cb >= 75) & (cb <= 132)
        skin_ratio = float(np.mean(skin_mask))
        skin_score = min(1.0, skin_ratio / 0.45)

        # 2. Specular glare penalty (phone screens / glossy photo reflections)
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        glare_ratio = float(np.mean(gray > 248))
        glare_score = max(0.0, 1.0 - (glare_ratio / 0.12))

        # 3. Texture & Moire FFT check
        lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        texture_score = min(1.0, max(0.0, (lap_var - 20.0) / 140.0))

        resized_gray = cv2.resize(gray, (128, 128)).astype(np.float32)
        fft = np.fft.fftshift(np.fft.fft2(resized_gray))
        mag = np.log1p(np.abs(fft))
        # Mask out low-frequency center (radius 10)
        cy, cx = 64, 64
        yy, xx = np.ogrid[:128, :128]
        dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
        high_freq = mag[dist > 22]
        peak_ratio = float(np.max(high_freq) / (np.mean(high_freq) + 1e-6)) if high_freq.size else 1.5
        # Unusually sharp periodic high-frequency grid peaks indicate moire from a display
        moire_score = 1.0 if peak_ratio < 2.6 else max(0.0, 1.0 - (peak_ratio - 2.6) / 1.5)

        # 4. Temporal micro-motion across burst frames (rejects static photo replay)
        motion_score = 0.65
        if len(frames_bgr) >= 2:
            diffs = []
            landmark_shifts = []
            for idx in range(1, len(frames_bgr)):
                prev_f = cv2.resize(frames_bgr[idx - 1], (320, 240))
                curr_f = cv2.resize(frames_bgr[idx], (320, 240))
                prev_gray = cv2.cvtColor(prev_f, cv2.COLOR_BGR2GRAY)
                curr_gray = cv2.cvtColor(curr_f, cv2.COLOR_BGR2GRAY)
                diffs.append(float(np.mean(cv2.absdiff(prev_gray, curr_gray))))

                if detections[idx - 1].landmarks and detections[idx].landmarks:
                    lm_a = np.asarray(detections[idx - 1].landmarks)
                    lm_b = np.asarray(detections[idx].landmarks)
                    landmark_shifts.append(float(np.mean(np.linalg.norm(lm_a - lm_b, axis=1))))

            avg_pixel_diff = float(np.mean(diffs)) if diffs else 0.0
            # Completely identical frames (diff < 0.25) => likely injected static image spoof
            if avg_pixel_diff < 0.25:
                return (
                    False,
                    0.15,
                    "Liveness check failed: static image detected. Please blink or move slightly in front of the live camera.",
                )
            # Natural micro-motion typically yields avg_pixel_diff in [0.5, 25]
            if 0.4 <= avg_pixel_diff <= 30.0:
                motion_score = 0.90
            elif avg_pixel_diff > 30.0:
                motion_score = 0.70
            else:
                motion_score = 0.35

            if landmark_shifts and float(np.mean(landmark_shifts)) > 45.0:
                return (
                    False,
                    0.25,
                    "Too much movement during capture. Please hold steady facing the camera.",
                )

        composite = (
            0.25 * skin_score
            + 0.20 * glare_score
            + 0.20 * texture_score
            + 0.15 * moire_score
            + 0.20 * motion_score
        )
        composite = round(float(composite), 3)

        if glare_ratio > 0.18:
            return False, composite, "Liveness check failed: strong screen glare or reflection detected."
        if skin_ratio < 0.12:
            return False, composite, "Liveness check failed: unclear facial skin region."

        return True, composite, "Liveness verified."
