from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path("", views.dashboard_redirect, name="dashboard_redirect"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("change-password/", views.change_password_view, name="change_password"),
    path("admin-panel/admins/", views.admin_account_list, name="admin_account_list"),
    path("admin-panel/admins/add/", views.admin_account_create, name="admin_account_create"),
    path("admin-panel/admins/<int:pk>/edit/", views.admin_account_edit, name="admin_account_edit"),
    path("admin-panel/admins/<int:pk>/toggle/", views.admin_account_toggle, name="admin_account_toggle"),
]
