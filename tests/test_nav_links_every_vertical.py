"""
Every navigation link a user is shown must work for that user.

For each business vertical, a manager and an agent land on their home page
(what "/" sends them to) and every in-app link in the sidebar, top bar,
dropdowns and mobile tab bar is requested. A link that answers 4xx/5xx means
the user is offered a page they cannot open (e.g. an agent shown a
manager-only page -> 403) or a dead page (404/410). Same contract as the
Cypress vertical smoke specs, run here so CI pinpoints every leak at once.
"""
import re

import pytest
from django.contrib.auth import get_user_model

from inventory.business_kinds import BusinessKind
from tenants.models import Business, Location, Membership

PASSWORD = "Nav-Check-2026!"
HREF = re.compile(r'href="(/[^"#?\s]*)')
SKIP_PREFIXES = ("/static/", "/media/", "/accounts/logout", "/logout", "/admin/", "/hq/", "/__")


def _users(kind):
    User = get_user_model()
    manager = User.objects.create_user(username=f"nav-m-{kind}", email=f"nav-m-{kind}@example.com",
                                       password=PASSWORD)
    business = Business.objects.create(name=f"Nav check {kind}", business_kind=kind, created_by=manager)
    Membership.objects.create(user=manager, business=business, role="MANAGER", status="ACTIVE")
    location = Location.objects.filter(business=business).first() or Location.objects.create(
        business=business, name="Main")
    agent = User.objects.create_user(username=f"nav-a-{kind}", email=f"nav-a-{kind}@example.com",
                                     password=PASSWORD)
    Membership.objects.create(user=agent, business=business, role="AGENT", status="ACTIVE", location=location)
    return {"manager": manager, "agent": agent}


def _nav_links(html):
    links = set()
    for href in HREF.findall(html):
        if href.startswith(SKIP_PREFIXES) or "logout" in href:
            continue
        links.add(href)
    return sorted(links)


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [k.value for k in BusinessKind])
def test_every_nav_link_opens_for_manager_and_agent(client, kind):
    users = _users(kind)
    problems = []
    for role, user in users.items():
        client.force_login(user)
        landing = client.get("/", follow=True)
        assert landing.status_code == 200, f"{kind} {role}: home answered {landing.status_code}"
        assert len(landing.redirect_chain) < 6, f"{kind} {role}: redirect loop {landing.redirect_chain}"
        for href in _nav_links(landing.content.decode("utf-8", "replace")):
            status = client.get(href).status_code
            if status >= 400:
                problems.append(f"{role} {href} -> {status}")
        client.logout()
    assert not problems, f"{kind}: links that do not open:\n  " + "\n  ".join(problems)
