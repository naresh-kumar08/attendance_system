/**
 * Face Camera Controller for Live Attendance Recognition & Biometric Enrollment.
 * Uses WebRTC getUserMedia + server-side YuNet/SFace detection & anti-spoofing.
 */
class FaceCameraController {
  constructor(options) {
    this.video = document.getElementById(options.videoId);
    this.canvas = document.getElementById(options.canvasId);
    this.statusEl = document.getElementById(options.statusId);
    this.detectUrl = options.detectUrl;
    this.mode = options.mode || "attendance"; // "attendance" | "enroll"
    this.markUrl = options.markUrl;
    this.enrollUrl = options.enrollUrl;
    this.onAttendanceSuccess = options.onAttendanceSuccess || null;
    this.onAttendanceError = options.onAttendanceError || null;
    this.onEnrollSample = options.onEnrollSample || null;
    this.onEnrollComplete = options.onEnrollComplete || null;

    this.stream = null;
    this.detectTimer = null;
    this.isBusy = false;
    this.isPaused = false;
    this.consecutiveFaceFrames = 0;
    this.cooldownUntil = 0;
    this.capturedFrames = [];
    this.lastBox = null;
  }

  async startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.setStatus("Camera API is unavailable in this browser. Use localhost or HTTPS.", "danger");
      return false;
    }
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
        audio: false,
      });
      this.video.srcObject = this.stream;
      await this.video.play();
      this.syncCanvasSize();
      this.setStatus("Camera active — align your face inside the frame", "primary");
      this.startDetectionLoop();
      return true;
    } catch (err) {
      let msg = "Camera permission denied or camera not found.";
      if (err.name === "NotAllowedError") {
        msg = "Camera permission denied. Please allow camera access in browser settings and reload.";
      } else if (err.name === "NotFoundError") {
        msg = "No webcam device detected. Connect a camera to continue.";
      }
      this.setStatus(msg, "danger");
      if (this.onAttendanceError) this.onAttendanceError(msg);
      return false;
    }
  }

  stopCamera() {
    if (this.detectTimer) {
      clearInterval(this.detectTimer);
      this.detectTimer = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    this.clearOverlay();
  }

  syncCanvasSize() {
    if (!this.video || !this.canvas) return;
    const w = this.video.videoWidth || 640;
    const h = this.video.videoHeight || 480;
    this.canvas.width = w;
    this.canvas.height = h;
  }

  captureDataUrl(maxWidth = 640, quality = 0.88) {
    const vw = this.video.videoWidth || 640;
    const vh = this.video.videoHeight || 480;
    const scale = Math.min(1, maxWidth / vw);
    const cw = Math.round(vw * scale);
    const ch = Math.round(vh * scale);
    const offscreen = document.createElement("canvas");
    offscreen.width = cw;
    offscreen.height = ch;
    const ctx = offscreen.getContext("2d");
    ctx.drawImage(this.video, 0, 0, cw, ch);
    return offscreen.toDataURL("image/jpeg", quality);
  }

  setStatus(text, tone = "primary") {
    if (!this.statusEl) return;
    const dotColors = {
      primary: "#3B82F6",
      success: "#22C55E",
      warning: "#F59E0B",
      danger: "#EF4444",
    };
    const color = dotColors[tone] || dotColors.primary;
    this.statusEl.innerHTML = `<span style="width:9px;height:9px;border-radius:50%;background:${color};display:inline-block;"></span><span></span>`;
    this.statusEl.querySelector("span:last-child").textContent = text;
  }

  clearOverlay() {
    if (!this.canvas) return;
    const ctx = this.canvas.getContext("2d");
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  drawFaceBox(box, landmarks, frameW, frameH, color = "#22C55E") {
    this.syncCanvasSize();
    const ctx = this.canvas.getContext("2d");
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    if (!box) return;

    const sx = this.canvas.width / frameW;
    const sy = this.canvas.height / frameH;
    const x = box[0] * sx;
    const y = box[1] * sy;
    const w = box[2] * sx;
    const h = box[3] * sy;

    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    const corner = Math.min(24, w * 0.22);

    // Draw modern corner brackets
    ctx.beginPath();
    ctx.moveTo(x, y + corner); ctx.lineTo(x, y); ctx.lineTo(x + corner, y);
    ctx.moveTo(x + w - corner, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + corner);
    ctx.moveTo(x + w, y + h - corner); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w - corner, y + h);
    ctx.moveTo(x + corner, y + h); ctx.lineTo(x, y + h); ctx.lineTo(x, y + h - corner);
    ctx.stroke();

    if (landmarks && landmarks.length) {
      ctx.fillStyle = color;
      landmarks.forEach(([lx, ly]) => {
        ctx.beginPath();
        ctx.arc(lx * sx, ly * sy, 2.5, 0, Math.PI * 2);
        ctx.fill();
      });
    }
  }

  startDetectionLoop() {
    if (this.detectTimer) clearInterval(this.detectTimer);
    this.detectTimer = setInterval(() => this.pollDetection(), 750);
  }

  async pollDetection() {
    if (!this.stream || this.isBusy || this.isPaused) return;
    if (this.video.readyState < 2) return;
    if (this.mode === "attendance" && Date.now() < this.cooldownUntil) return;

    const previewImg = this.captureDataUrl(400, 0.78);
    try {
      const resp = await fetch(this.detectUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": window.PF.getCsrfToken(),
        },
        body: JSON.stringify({ image: previewImg }),
      });
      const data = await resp.json();

      if (data.ok && data.num_faces === 1) {
        this.lastBox = data;
        this.drawFaceBox(data.box, data.landmarks, data.frame_width, data.frame_height, "#22C55E");
        this.consecutiveFaceFrames += 1;
        if (this.mode === "attendance") {
          this.setStatus("Face detected — hold steady for verification...", "success");
          if (this.consecutiveFaceFrames >= 2) {
            this.consecutiveFaceFrames = 0;
            await this.runAttendanceBurst();
          }
        } else {
          this.setStatus("Face locked — ready to capture sample", "success");
        }
      } else {
        this.consecutiveFaceFrames = 0;
        this.lastBox = null;
        this.clearOverlay();
        const msg = data.error || "Position one face clearly inside the camera frame.";
        this.setStatus(msg, data.num_faces > 1 ? "danger" : "warning");
      }
    } catch (e) {
      // Transient network hiccup; keep polling gently
    }
  }

  async captureBurst(count = 3, intervalMs = 220) {
    const frames = [];
    for (let i = 0; i < count; i++) {
      frames.push(this.captureDataUrl(640, 0.88));
      if (i < count - 1) {
        await new Promise((res) => setTimeout(res, intervalMs));
      }
    }
    return frames;
  }

  async runAttendanceBurst() {
    if (this.isBusy || !this.stream) return;
    this.isBusy = true;
    this.setStatus("Verifying liveness & matching identity...", "primary");
    try {
      const frames = await this.captureBurst(3, 220);
      const resp = await fetch(this.markUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": window.PF.getCsrfToken(),
        },
        body: JSON.stringify({ frames }),
      });
      const data = await resp.json();

      if (resp.ok && data.ok) {
        this.setStatus(data.message || "Attendance Marked Successfully!", "success");
        this.cooldownUntil = Date.now() + 7000;
        if (this.onAttendanceSuccess) this.onAttendanceSuccess(data);
      } else {
        const errMsg = data.error || "Recognition failed. Please try again.";
        this.setStatus(errMsg, "danger");
        this.cooldownUntil = Date.now() + 3500;
        if (this.onAttendanceError) this.onAttendanceError(errMsg, data);
      }
    } catch (err) {
      const msg = "Server communication error while marking attendance.";
      this.setStatus(msg, "danger");
      if (this.onAttendanceError) this.onAttendanceError(msg);
    } finally {
      this.isBusy = false;
    }
  }

  async captureEnrollmentSample() {
    if (!this.stream) {
      window.PF.showToast("Start the camera before capturing samples.", "warning");
      return null;
    }
    const frame = this.captureDataUrl(640, 0.90);
    const resp = await fetch(this.detectUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": window.PF.getCsrfToken(),
      },
      body: JSON.stringify({ image: frame }),
    });
    const data = await resp.json();
    if (!data.ok || data.num_faces !== 1) {
      window.PF.showToast(data.error || "Ensure exactly one clear face is visible.", "danger");
      return null;
    }
    this.capturedFrames.push(frame);
    if (this.onEnrollSample) this.onEnrollSample(frame, this.capturedFrames.length);
    return frame;
  }

  resetEnrollmentSamples() {
    this.capturedFrames = [];
  }

  async submitEnrollment(consentChecked) {
    if (!consentChecked) {
      window.PF.showToast("Employee biometric consent checkbox must be checked.", "warning");
      return { ok: false, error: "Consent required." };
    }
    if (this.capturedFrames.length < 3) {
      window.PF.showToast("Please capture at least 3 face samples (5 recommended).", "warning");
      return { ok: false, error: "Insufficient samples." };
    }
    this.isBusy = true;
    try {
      const resp = await fetch(this.enrollUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": window.PF.getCsrfToken(),
        },
        body: JSON.stringify({
          consent: true,
          frames: this.capturedFrames,
        }),
      });
      const data = await resp.json();
      if (resp.ok && data.ok) {
        this.capturedFrames = [];
        if (this.onEnrollComplete) this.onEnrollComplete(data);
      } else {
        window.PF.showToast(data.error || "Enrollment failed.", "danger");
      }
      return data;
    } finally {
      this.isBusy = false;
    }
  }
}

window.FaceCameraController = FaceCameraController;
