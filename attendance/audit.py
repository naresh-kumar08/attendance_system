from .models import AuditLog


def get_client_ip(request) -> str | None:
    if request is None:
        return None
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit(
    *,
    request=None,
    actor=None,
    action: str,
    target_model: str,
    target_id: str = "",
    previous_value=None,
    new_value=None,
    description: str = "",
) -> AuditLog:
    user = actor
    if user is None and request is not None and getattr(request, "user", None) is not None:
        if request.user.is_authenticated:
            user = request.user
    username = user.username if user else "system"
    return AuditLog.objects.create(
        actor=user,
        actor_username=username,
        action=action,
        target_model=target_model,
        target_id=str(target_id),
        previous_value=previous_value,
        new_value=new_value,
        description=description,
        ip_address=get_client_ip(request),
    )
