from django.urls import path
from . import views

app_name = "attendance"

urlpatterns = [
    # Admin routes
    path("admin-panel/dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("admin-panel/kiosk/", views.kiosk_attendance_view, name="kiosk"),
    path("admin-panel/attendance/", views.attendance_history, name="history"),
    path("admin-panel/attendance/manual/", views.attendance_manual_create, name="manual_create"),
    path("admin-panel/attendance/<int:pk>/edit/", views.attendance_edit, name="edit"),
    path("admin-panel/attendance/<int:pk>/delete/", views.attendance_delete, name="delete"),
    path("admin-panel/attendance/board/<str:board_type>/", views.daily_status_board, name="status_board"),
    path("admin-panel/settings/", views.attendance_settings_view, name="settings"),
    path("admin-panel/holidays/", views.holiday_list, name="holidays"),
    path("admin-panel/holidays/add/", views.holiday_create, name="holiday_create"),
    path("admin-panel/holidays/<int:pk>/delete/", views.holiday_delete, name="holiday_delete"),
    path("admin-panel/leaves/", views.leave_list, name="leaves"),
    path("admin-panel/leaves/<int:pk>/<str:decision>/", views.leave_action, name="leave_action"),
    path("admin-panel/activity-logs/", views.activity_logs_view, name="activity_logs"),

    # Employee portal routes
    path("employee/attendance/", views.employee_attendance_view, name="employee_attendance"),
    path("employee/history/", views.employee_history_view, name="employee_history"),
    path("employee/summary/", views.employee_summary_view, name="employee_summary"),
]
