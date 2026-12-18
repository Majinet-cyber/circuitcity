import json

from django import template
from django.templatetags.static import static
from django.urls import reverse
from django.utils.safestring import mark_safe

from offline.flags import offline_enabled, offline_session_hours

register = template.Library()


def _business(context):
    req = context.get("request")
    biz = context.get("business") or getattr(req, "business", None)
    if biz is None and req is not None and getattr(req, "user", None) and req.user.is_authenticated:
        try:
            from inventory.helpers import get_active_business

            biz = get_active_business(req)
        except Exception:
            biz = None
    return req, biz


@register.simple_tag(takes_context=True)
def offline_config(context):
    """<head>: tells the SW cleanup whether the offline worker may stay, and configures em-offline.js."""
    req, biz = _business(context)
    on = bool(req is not None and getattr(req, "user", None) and req.user.is_authenticated and offline_enabled(biz))
    if not on:
        return mark_safe("<script>window.EM_OFFLINE={enabled:false};</script>")
    from django.conf import settings

    from offline.models import SyncOperation

    try:
        conflicts = SyncOperation.objects.filter(business=biz, status=SyncOperation.CONFLICT).count()
    except Exception:
        conflicts = 0
    cfg = {"enabled": True, "business_id": biz.pk, "user_id": req.user.pk, "session_hours": offline_session_hours(),
           "version": getattr(settings, "APP_VERSION", "") or str(getattr(settings, "BUILD_ID", "")),
           "ping_url": reverse("offline:ping"), "sync_url": reverse("offline:sync"),
           "status_url": reverse("offline:status"), "sw_url": reverse("offline:sw"), "conflicts": conflicts}
    data = json.dumps(cfg).replace("<", "\\u003c")
    return mark_safe(f"<script>window.EM_OFFLINE={data};</script>"
                     f'<script src="{static("js/offline/em-offline.js")}?v={cfg["version"]}" defer></script>')
