"""
Helpers for the current manager signup (3 steps: account -> store -> agree & create).

The flow used to have 4 steps (a logo upload step 3); the logo step was removed
and step 4 is now step 3. Old step numbers redirect to the right step.
"""
from django.urls import reverse

STRONG_PASSWORD = "Lilongwe-Till-5562!"


def signup_url():
    return reverse("accounts:signup_manager")


def post_step1(client, email, full_name="Test Manager", password=STRONG_PASSWORD):
    return client.post(f"{signup_url()}?step=1", {
        "step": "1", "action": "next", "email": email, "full_name": full_name,
        "password1": password, "password2": password,
    })


def post_step2(client, business_name, business_kind="phones", subdomain="", country="MW", currency=""):
    data = {"step": "2", "action": "next", "business_name": business_name, "business_kind": business_kind,
            "subdomain": subdomain, "country": country}
    if currency:
        data["currency"] = currency
    return client.post(f"{signup_url()}?step=2", data)


def post_step3(client, extra=None, files=None):
    data = {"step": "3", "action": "create", "agree": "on"}
    data.update(extra or {})
    if files:
        data.update(files)
    return client.post(f"{signup_url()}?step=3", data)


def complete_signup(client, email, business_name, business_kind="phones", subdomain="", password=STRONG_PASSWORD):
    r1 = post_step1(client, email, password=password)
    r2 = post_step2(client, business_name, business_kind, subdomain)
    r3 = post_step3(client)
    return r1, r2, r3
