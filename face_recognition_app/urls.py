from django.urls import path
from . import views

app_name = "face_recognition_app"

urlpatterns = [
    path("admin-panel/employees/<int:pk>/enroll-face/", views.enroll_face_page, name="enroll_face_page"),
    path("api/face/detect/", views.api_detect_preview, name="api_detect_preview"),
    path("api/face/enroll/<int:pk>/", views.api_enroll_face, name="api_enroll_face"),
    path("api/face/mark-attendance/", views.api_mark_attendance, name="api_mark_attendance"),
]
