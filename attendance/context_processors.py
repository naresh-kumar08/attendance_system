from .models import AttendanceSettings


def site_settings(request):
    """Inject company name and basic theme settings into all templates."""
    try:
        rules = AttendanceSettings.get_solo()
        return {"site_rules": rules}
    except Exception:
        return {"site_rules": None}
