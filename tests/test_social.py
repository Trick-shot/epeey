"""Sign in with Google and Apple: tokens signed with a test key stand in for the providers'."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from rest_framework.test import APIClient

from apps.accounts import social
from apps.accounts.models import SocialLogin, User
from apps.tenancy.models import MemberInvite, Membership

from .conftest import client_for

pytestmark = pytest.mark.django_db

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
GOOGLE_WEB = "web.apps.googleusercontent.com"
APPLE_WEB = "tz.epeey.web"


@pytest.fixture(autouse=True)
def providers(settings, monkeypatch):
    settings.SOCIAL_CLIENT_IDS = {"google": [GOOGLE_WEB, "android.apps.googleusercontent.com"], "apple": [APPLE_WEB, "tz.epeey.app"]}
    monkeypatch.setattr(social, "_signing_key", lambda provider, token: KEY.public_key())


def token(provider="google", sub="g-1", email="amina@gmail.com", verified=True, aud=None, iss=None, exp=None, key=KEY, **extra):
    now = int(time.time())
    claims = {
        "iss": iss or social.ISSUERS[provider][0], "aud": aud or (GOOGLE_WEB if provider == "google" else APPLE_WEB),
        "sub": sub, "iat": now, "exp": exp or now + 3600, "email": email,
        "email_verified": verified if provider == "google" else str(verified).lower(), **extra,
    }
    return jwt.encode(claims, key, algorithm="RS256")


def post(provider, id_token, **data):
    return APIClient().post(f"/api/auth/social/{provider}/", {"id_token": id_token, **data}, format="json")


def test_config_shows_only_providers_that_are_set_up(settings):
    r = APIClient().get("/api/auth/social/config/").json()
    assert r["google_client_id"] == GOOGLE_WEB and r["apple_client_id"] == APPLE_WEB and r["apple_redirect_uri"]
    settings.SOCIAL_CLIENT_IDS = {"google": [], "apple": []}
    r = APIClient().get("/api/auth/social/config/").json()
    assert r == {"google_client_id": "", "apple_client_id": "", "apple_redirect_uri": ""}
    assert post("google", token()).status_code == 503


def test_new_google_account_gets_a_workspace_and_needs_a_phone():
    r = post("google", token(name="Amina Juma"))
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["created"] and body["phone_needed"] and body["workspace"] == "amina"
    user = User.objects.get(email="amina@gmail.com")
    assert user.full_name == "Amina Juma" and user.email_verified_at and not user.has_usable_password()
    assert Membership.objects.get(user=user).role == "admin"

    me = APIClient()
    me.credentials(HTTP_AUTHORIZATION=f"Bearer {body['access']}")
    data = me.get("/api/me/").json()
    assert data["social_logins"] == [{"provider": "google", "email": "amina@gmail.com"}]
    assert data["email_verified"] and not data["has_password"]

    # Next time: the same account, nothing new made.
    again = post("google", token())
    assert again.status_code == 200 and not again.json()["created"]
    assert User.objects.count() == 1 and SocialLogin.objects.count() == 1


def test_apple_name_comes_from_the_app_and_a_relay_email_is_fine():
    r = post("apple", token("apple", sub="001.abc", email="x7q@privaterelay.appleid.com"), full_name="Baraka Mushi")
    assert r.status_code == 201, r.content
    assert User.objects.get(email="x7q@privaterelay.appleid.com").full_name == "Baraka Mushi"


@pytest.mark.parametrize("bad", [
    {"aud": "someone-elses-app"},
    {"iss": "https://evil.example"},
    {"exp": int(time.time()) - 3600},
    {"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)},
])
def test_tokens_that_are_not_ours_are_refused(bad):
    assert post("google", token(**bad)).status_code == 401
    assert not User.objects.exists()


def test_unverified_email_is_refused():
    r = post("google", token(verified=False))
    assert r.status_code == 400 and r.json()["code"] == "no_email"


def test_links_to_an_account_whose_email_was_proven(mailoutbox):
    import re

    c = APIClient()
    c.post("/api/auth/register/", {"email": "amina@gmail.com", "password": "long-enough-pass-1"}, format="json")
    code = re.search(r"Your code: (\d{6})", mailoutbox[0].body).group(1)
    c.post("/api/auth/register/verify/", {"email": "amina@gmail.com", "code": code}, format="json")

    r = post("google", token())
    assert r.status_code == 200 and not r.json()["created"] and r.json()["workspace"] == "amina"
    assert SocialLogin.objects.get().user.email == "amina@gmail.com"


def test_refuses_an_unproven_account_with_a_password():
    # Someone set a password on this email without ever proving it (an invite link sent by SMS
    # to a number an admin typed). Google must not hand them the real owner's sign-in.
    User.objects.create_user(email="amina@gmail.com", password="someone-elses-pass-1")
    r = post("google", token())
    assert r.status_code == 409 and r.json()["code"] == "password_account"
    assert not SocialLogin.objects.exists()


def test_waiting_invite_is_turned_on_and_its_link_closed(api_a, ws_a):
    api_a.post(f"/api/workspaces/{ws_a.slug}/members/", {"email": "amina@gmail.com", "full_name": "Amina", "role": "door_staff", "phone": "+255712000111"})
    invite = MemberInvite.objects.get(user__email="amina@gmail.com")

    r = post("google", token())
    assert r.status_code == 200, r.content
    assert r.json()["workspace"] == ws_a.slug and not r.json()["created"]
    assert Membership.objects.get(user__email="amina@gmail.com").is_active
    invite.refresh_from_db()
    assert invite.used_at is not None
    assert APIClient().post(f"/api/invites/{invite.token}/", {"password": "long-enough-password-1"}).status_code == 400


def test_connect_from_settings_then_remove(admin_a):
    c = client_for(admin_a)
    r = c.post("/api/me/social/apple/", {"id_token": token("apple", sub="001.x", email="other@icloud.com")}, format="json")
    assert r.status_code == 200 and r.json()["social_logins"][0]["provider"] == "apple"
    # Now Apple signs in to this account, though its email is different.
    assert post("apple", token("apple", sub="001.x", email="other@icloud.com")).json()["created"] is False
    assert c.delete("/api/me/social/apple/").status_code == 200
    assert not SocialLogin.objects.exists()


def test_an_identity_belongs_to_one_account(admin_a, admin_b):
    assert client_for(admin_a).post("/api/me/social/google/", {"id_token": token(sub="g-9")}, format="json").status_code == 200
    r = client_for(admin_b).post("/api/me/social/google/", {"id_token": token(sub="g-9")}, format="json")
    assert r.status_code == 409 and r.json()["code"] == "taken"


def test_cannot_remove_the_last_way_in():
    body = post("google", token()).json()
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {body['access']}")
    r = c.delete("/api/me/social/google/")
    assert r.status_code == 409 and r.json()["code"] == "last_way_in"


def test_switched_off_account_cannot_sign_in():
    post("google", token())
    User.objects.filter(email="amina@gmail.com").update(is_active=False)
    assert post("google", token()).status_code == 403


def test_email_sign_up_also_closes_open_invite_links(api_a, ws_a, mailoutbox):
    import re

    api_a.post(f"/api/workspaces/{ws_a.slug}/members/", {"email": "amina@gmail.com", "role": "door_staff", "phone": "+255712000111"})
    invite = MemberInvite.objects.get(user__email="amina@gmail.com")
    mailoutbox.clear()
    c = APIClient()
    c.post("/api/auth/register/", {"email": "amina@gmail.com", "password": "long-enough-pass-1"}, format="json")
    code = re.search(r"Your code: (\d{6})", mailoutbox[0].body).group(1)
    assert c.post("/api/auth/register/verify/", {"email": "amina@gmail.com", "code": code}, format="json").status_code == 201
    assert User.objects.get(email="amina@gmail.com").email_verified_at
    assert APIClient().post(f"/api/invites/{invite.token}/", {"password": "long-enough-password-2"}).status_code == 400
