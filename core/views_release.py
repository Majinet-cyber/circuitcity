"""About Emajinet: running version, build for support, release history, update check."""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render

from core import release


@login_required
def about_emajinet(request):
    if not getattr(settings, "EMAJINET_UPDATES", False):
        raise Http404
    try:
        history = release.releases()
    except (OSError, ValueError):
        history = [release.current()]
    return render(request, "core/about_emajinet.html", {
        "current": release.current(),
        "history": history[:12],
        "build": getattr(settings, "BUILD_ID", release.build_id()),
    })
