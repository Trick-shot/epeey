"""
Sign in with Google or Apple.

The phone app (and the web page) gets an ID token from Google or Apple and posts it here.
We check the token ourselves against the provider's published keys: the signature, who
issued it, that it was made for one of our client ids, and that it hasn't expired. Only
then do we trust the email in it, and only when the provider says that email is verified.

What happens next (decided in docs/epeey/epeey-app.md, Onboarding):
- The identity is already linked: sign that account in.
- An account has this email: link the identity only if that account's email is proven
  (a sign-up code, or Google or Apple earlier). An account nobody has set a password on
  (an invite waiting to be accepted) counts too, since nobody can sign in to it yet.
  Otherwise refuse, so someone who signed up first with another person's email can't
  have Google or Apple handed to them. The owner signs in with the password and connects
  Google or Apple from their account instead.
- No account: make one with its own workspace, the same as an email sign-up, and tell
  the app the phone step is still to come.
"""

from dataclasses import dataclass

import jwt
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.tenancy.models import Membership, Workspace

from .models import SocialLogin, User
from .signup import close_open_links, own_workspace

ISSUERS = {
    SocialLogin.GOOGLE: ("https://accounts.google.com", "accounts.google.com"),
    SocialLogin.APPLE: ("https://appleid.apple.com",),
}
KEYS_URLS = {
    SocialLogin.GOOGLE: "https://www.googleapis.com/oauth2/v3/certs",
    SocialLogin.APPLE: "https://appleid.apple.com/auth/keys",
}
# Clock drift between our server and the provider's, in seconds.
LEEWAY = 60

_key_clients: dict[str, jwt.PyJWKClient] = {}


class SocialError(Exception):
    def __init__(self, message: str, *, status: int = 400, code: str = "invalid"):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


@dataclass
class Identity:
    provider: str
    subject: str
    email: str
    name: str


def client_ids(provider: str) -> list[str]:
    """Every client id a token may be made for: the web one and the iPhone and Android ones."""
    return list(settings.SOCIAL_CLIENT_IDS.get(provider) or [])


def _signing_key(provider: str, token: str):
    client = _key_clients.get(provider)
    if client is None:
        # PyJWKClient caches the keys and fetches again when it meets a key id it doesn't know.
        client = _key_clients[provider] = jwt.PyJWKClient(KEYS_URLS[provider], cache_keys=True, lifespan=6 * 3600, timeout=10)
    return client.get_signing_key_from_jwt(token).key


def verify_token(provider: str, token: str) -> Identity:
    if provider not in ISSUERS:
        raise SocialError("Unknown sign-in provider.")
    audience = client_ids(provider)
    if not audience:
        raise SocialError(f"{provider.title()} sign-in isn't set up yet.", status=503, code="not_configured")
    if not token:
        raise SocialError("The sign-in token is missing.")
    try:
        key = _signing_key(provider, token)
        claims = jwt.decode(
            token, key, algorithms=["RS256"], audience=audience, issuer=ISSUERS[provider],
            leeway=LEEWAY, options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWKClientConnectionError:
        raise SocialError(f"Couldn't reach {provider.title()} to check the sign-in. Try again.", status=503, code="unavailable")
    except jwt.PyJWTError:
        raise SocialError(f"{provider.title()} sign-in didn't finish. Try again.", status=401)

    email = (claims.get("email") or "").strip()
    # Google sends a boolean; Apple has sent both a boolean and the string "true".
    verified = str(claims.get("email_verified", "")).lower() == "true"
    if not email or not verified:
        raise SocialError(f"Your {provider.title()} account didn't share a verified email, so we can't sign you in with it.", code="no_email")
    return Identity(provider=provider, subject=str(claims["sub"]), email=User.objects.normalize_email(email), name=(claims.get("name") or "").strip())


@dataclass
class SignInResult:
    user: User
    workspace: Workspace | None
    created: bool


def sign_in(identity: Identity, *, full_name: str = "") -> SignInResult:
    """full_name: Apple gives the name to the app once, at the first sign-in, and never in
    the token, so the app passes it along. Used only when the account has no name yet."""
    name = identity.name or full_name.strip()[:120]
    now = timezone.now()
    with transaction.atomic():
        link = SocialLogin.objects.select_for_update().select_related("user").filter(provider=identity.provider, subject=identity.subject).first()
        if link:
            if not link.user.is_active:
                raise SocialError("This account is switched off. Contact Epeey support.", status=403, code="inactive")
            link.email, link.last_used_at = identity.email, now
            link.save(update_fields=["email", "last_used_at"])
            return SignInResult(link.user, _first_workspace(link.user), created=False)

        user = User.objects.select_for_update().filter(email__iexact=identity.email).first()
        if user is not None:
            if not user.is_active:
                raise SocialError("This account is switched off. Contact Epeey support.", status=403, code="inactive")
            if SocialLogin.objects.filter(user=user, provider=identity.provider).exists():
                # The account already has a different Google (or Apple) identity.
                raise SocialError(
                    f"This email's Epeey account is connected to another {identity.provider.title()} account. Sign in with that one, or with your password.",
                    status=409, code="other_identity",
                )
            waiting = not user.has_usable_password()
            if user.email_verified_at is None and not waiting:
                raise SocialError(
                    f"This email already has an Epeey account. Sign in with your password, then connect {identity.provider.title()} in Settings.",
                    status=409, code="password_account",
                )
            if waiting:
                # An invite waiting to be accepted: Google or Apple proves the email, the
                # same as a sign-up code would, so turn on what they were invited to.
                close_open_links(user)
                Membership.objects.filter(user=user).update(is_active=True)
            created = False
        else:
            user = User.objects.create_user(email=identity.email, password=None, full_name=name)
            created = True

        fields = ["email_verified_at"]
        if user.email_verified_at is None:
            user.email_verified_at = now
        if name and not user.full_name:
            user.full_name = name
            fields.append("full_name")
        user.save(update_fields=fields)
        SocialLogin.objects.create(user=user, provider=identity.provider, subject=identity.subject, email=identity.email, last_used_at=now)
        workspace = own_workspace(user) if created else _first_workspace(user)
        return SignInResult(user, workspace, created=created)


def connect(user: User, identity: Identity) -> SocialLogin:
    """Connect Google or Apple to the account that is signed in (Settings). Signing in with
    the password and holding the provider account proves both, so the emails may differ."""
    with transaction.atomic():
        taken = SocialLogin.objects.filter(provider=identity.provider, subject=identity.subject).first()
        if taken and taken.user_id != user.pk:
            raise SocialError(f"That {identity.provider.title()} account is already connected to another Epeey account.", status=409, code="taken")
        if taken:
            return taken
        if SocialLogin.objects.filter(user=user, provider=identity.provider).exists():
            raise SocialError(f"Your account already has a {identity.provider.title()} account connected. Remove it first.", status=409, code="other_identity")
        if identity.email.lower() == user.email.lower() and user.email_verified_at is None:
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        return SocialLogin.objects.create(user=user, provider=identity.provider, subject=identity.subject, email=identity.email)


def disconnect(user: User, provider: str) -> None:
    """Remove Google or Apple, but never the last way in."""
    link = SocialLogin.objects.filter(user=user, provider=provider).first()
    if link is None:
        return
    others = SocialLogin.objects.filter(user=user).exclude(pk=link.pk).exists()
    if not user.has_usable_password() and not others:
        raise SocialError(f"Set a password first, so you can still sign in without {provider.title()}.", status=409, code="last_way_in")
    link.delete()


def _first_workspace(user: User) -> Workspace | None:
    m = Membership.objects.filter(user=user, is_active=True).select_related("workspace").order_by("id").first()
    return m.workspace if m else None
