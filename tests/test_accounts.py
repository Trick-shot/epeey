import pytest
from rest_framework.test import APIClient

from apps.tenancy.models import MemberInvite, Membership

from .conftest import client_for

pytestmark = pytest.mark.django_db


def test_invite_set_password_login_me(api_a, ws_a, mailoutbox):
    r = api_a.post(f"/api/workspaces/{ws_a.slug}/members/", {"email": "new@nyoni.tz", "full_name": "New Person", "role": "door_staff"})
    assert r.status_code == 201 and r.data["is_active"] is False
    invite = MemberInvite.objects.get(user__email="new@nyoni.tz")
    assert len(mailoutbox) == 1 and str(invite.token) in mailoutbox[0].body

    anon = APIClient()
    info = anon.get(f"/api/invites/{invite.token}/")
    assert info.status_code == 200 and info.data["workspace_name"] == ws_a.name and info.data["valid"]

    r = anon.post(f"/api/invites/{invite.token}/", {"password": "short"})
    assert r.status_code == 400
    r = anon.post(f"/api/invites/{invite.token}/", {"password": "long-enough-password-1"})
    assert r.status_code == 200
    assert Membership.objects.get(user__email="new@nyoni.tz").is_active
    assert anon.post(f"/api/invites/{invite.token}/", {"password": "long-enough-password-1"}).status_code == 400

    tok = anon.post("/api/auth/token/", {"email": "new@nyoni.tz", "password": "long-enough-password-1"})
    assert tok.status_code == 200 and "access" in tok.data
    anon.credentials(HTTP_AUTHORIZATION=f"Bearer {tok.data['access']}")
    me = anon.get("/api/me/")
    assert me.data["memberships"][0]["workspace"]["slug"] == ws_a.slug
    assert me.data["memberships"][0]["role"] == "door_staff"


def test_admin_cannot_remove_self(api_a, ws_a, admin_a):
    m = Membership.objects.get(user=admin_a, workspace=ws_a)
    assert api_a.delete(f"/api/workspaces/{ws_a.slug}/members/{m.pk}/").status_code == 400


def test_member_of_two_workspaces_sees_both(admin_a, ws_b):
    Membership.objects.create(user=admin_a, workspace=ws_b, role="door_staff", is_active=True)
    me = client_for(admin_a).get("/api/me/")
    assert {m["workspace"]["slug"] for m in me.data["memberships"]} == {"nyoni", "kili"}


def _post(client, path, data):
    return client.post(path, data, content_type="application/json")


def _code_from(mail) -> str:
    import re

    return re.search(r"Your code: (\d{6})", mail.body).group(1)


def test_register_sends_a_code_and_creates_nothing(mailoutbox):
    from apps.accounts.models import User
    from apps.tenancy.models import Workspace

    r = _post(APIClient(), "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"})
    assert r.status_code == 202, r.content
    assert r.json()["email"] == "new@owner.tz"
    assert len(mailoutbox) == 1 and mailoutbox[0].to == ["new@owner.tz"]
    assert not User.objects.filter(email="new@owner.tz").exists()
    assert not Workspace.objects.filter(slug="new").exists()


def test_register_then_code_creates_workspace_and_signs_in(mailoutbox):
    client = APIClient()
    _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1", "full_name": "New Owner"})
    r = _post(client, "/api/auth/register/verify/", {"email": "NEW@owner.tz", "code": _code_from(mailoutbox[0])})
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["workspace"] == "new"
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {body['access']}")
    me = client.get("/api/me/").json()
    assert me["full_name"] == "New Owner"
    assert me["memberships"][0]["role"] == "admin"
    assert me["memberships"][0]["workspace"]["event_count"] == 0
    # the password chosen in step 1 works
    assert _post(APIClient(), "/api/auth/token/", {"email": "new@owner.tz", "password": "long-enough-pass-1"}).status_code == 200
    # the code is single use, and the email is now taken
    assert _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": _code_from(mailoutbox[0])}).status_code == 400
    assert _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"}).status_code == 400


def test_wrong_codes_are_counted_and_lock_after_five(mailoutbox):
    client = APIClient()
    _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"})
    right = _code_from(mailoutbox[0])
    wrong = f"{(int(right) + 1) % 1_000_000:06d}"
    for left in (4, 3, 2, 1):
        r = _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": wrong})
        assert r.status_code == 400 and f"{left} tr" in r.json()["code"][0]
    _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": wrong})
    r = _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": right})
    assert r.status_code == 400 and "new code" in r.json()["code"][0]


def test_expired_code_is_refused(mailoutbox):
    from django.utils import timezone

    from apps.accounts.models import SignupCode

    client = APIClient()
    _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"})
    SignupCode.objects.update(expires_at=timezone.now())
    r = _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": _code_from(mailoutbox[0])})
    assert r.status_code == 400 and "expired" in r.json()["code"][0]


def test_resend_replaces_the_code(mailoutbox):
    from datetime import timedelta

    from django.utils import timezone

    from apps.accounts.models import SignupCode

    client = APIClient()
    assert _post(client, "/api/auth/register/resend/", {"email": "nobody@owner.tz"}).status_code == 200 and not mailoutbox
    _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"})
    assert _post(client, "/api/auth/register/resend/", {"email": "new@owner.tz"}).status_code == 429
    SignupCode.objects.update(created_at=timezone.now() - timedelta(minutes=1))
    assert _post(client, "/api/auth/register/resend/", {"email": "new@owner.tz"}).status_code == 200
    assert len(mailoutbox) == 2
    old, new = _code_from(mailoutbox[0]), _code_from(mailoutbox[1])
    if old != new:
        assert _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": old}).status_code == 400
    r = _post(client, "/api/auth/register/verify/", {"email": "new@owner.tz", "code": new})
    assert r.status_code == 201, r.content


def test_signing_up_with_an_invited_email_needs_the_code(api_a, ws_a, mailoutbox):
    """The hole this closes: sign-up used to switch on someone else's pending invite at once."""
    api_a.post(f"/api/workspaces/{ws_a.slug}/members/", {"email": "staff@nyoni.tz", "role": "coordinator"})
    mailoutbox.clear()
    client = APIClient()
    r = _post(client, "/api/auth/register/", {"email": "staff@nyoni.tz", "password": "long-enough-pass-1"})
    assert r.status_code == 202 and "access" not in r.json()
    m = Membership.objects.get(user__email="staff@nyoni.tz")
    assert m.is_active is False and not m.user.has_usable_password()
    assert _post(client, "/api/auth/register/verify/", {"email": "staff@nyoni.tz", "code": "000000"}).status_code == 400
    m.refresh_from_db()
    assert m.is_active is False

    r = _post(client, "/api/auth/register/verify/", {"email": "staff@nyoni.tz", "code": _code_from(mailoutbox[0])})
    assert r.status_code == 201 and r.json()["workspace"] == ws_a.slug
    m.refresh_from_db()
    assert m.is_active is True


def test_too_many_codes_in_an_hour(mailoutbox):
    client = APIClient()
    for _ in range(5):
        assert _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"}).status_code == 202
    assert _post(client, "/api/auth/register/", {"email": "new@owner.tz", "password": "long-enough-pass-1"}).status_code == 429


def test_forgot_password_is_quiet_and_sends_a_link(mailoutbox, admin_a):
    client = APIClient()
    r = client.post("/api/auth/forgot/", {"email": "nobody@nowhere.tz"}, content_type="application/json")
    assert r.status_code == 200 and not mailoutbox
    r = client.post("/api/auth/forgot/", {"email": admin_a.email}, content_type="application/json")
    assert r.status_code == 200
    assert len(mailoutbox) == 1 and "/set-password/" in mailoutbox[0].body
    # The product is Epeey; the company (PlatformSettings.business_name) signs the footer.
    assert mailoutbox[0].subject == "Reset your Epeey password"
    html = mailoutbox[0].alternatives[0][0]
    assert "Trickshot Invitations" not in html and "Epeey by Trickshot" in html
