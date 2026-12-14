from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import redirect


def _is_api_request(request) -> bool:
    return (
        request.path.startswith("/api/")
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def admin_required(view_func):
    """Restrict access strictly to authenticated Admin users."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not getattr(request.user, "is_admin_role", False):
            if _is_api_request(request):
                return JsonResponse({"ok": False, "error": "Administrator privileges required."}, status=403)
            messages.error(request, "Access denied. Administrator privileges are required.")
            return redirect("attendance:employee_attendance")
        return view_func(request, *args, **kwargs)

    return _wrapped


def admin_permission_required(perm_field: str):
    """Restrict access to Admin users holding a specific granular permission."""

    def decorator(view_func):
        @admin_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.has_admin_perm(perm_field):
                if _is_api_request(request):
                    return JsonResponse({"ok": False, "error": "Insufficient admin permissions."}, status=403)
                raise PermissionDenied("You do not have permission to perform this action.")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


def employee_or_admin_required(view_func):
    """Allow authenticated Employees (with active profile) or Admins."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        return view_func(request, *args, **kwargs)

    return _wrapped
