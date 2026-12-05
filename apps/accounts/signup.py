"""
Self-serve sign up in two steps, so an account only exists once its email is proven:

1. start_signup(): checks the email and password, stores them with a 6-digit code
   (both hashed) and emails the code. No user, workspace or membership is made.
2. verify_signup(): the right code within 15 minutes and 5 tries creates the user and
   their workspace, or activates the workspaces they were already invited to.
"""

import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.tenancy.models import Membership, Workspace
from apps.tenancy.permissions import ADMIN

from .emails import send_code_email
from .models import SignupCode, User

CODE_TTL = timedelta(minutes=15)
MAX_ATTEMPTS = 5
# New codes for one email per hour. With 5 tries each, guessing stays below 1 in 40,000.
MAX_CODES_PER_HOUR = 5
RESEND_AFTER = timedelta(seconds=30)


class SignupError(Exception):
    def __init__(self, message: str, *, status: int = 400, field: str = "code"):
        super().__init__(message)
        self.message, self.status, self.field = message, status, field


def _hash(email: str, code: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), f"{email.lower()}:{code}".encode(), hashlib.sha256).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _pending(email: str):
    return SignupCode.objects.filter(email__iexact=email, used_at__isnull=True, expires_at__gt=timezone.now()).first()


def _issue(email: str, full_name: str, password_hash: str) -> SignupCode:
    since = timezone.now() - timedelta(hours=1)
    if SignupCode.objects.filter(email__iexact=email, created_at__gte=since).count() >= MAX_CODES_PER_HOUR:
        raise SignupError("Too many codes for this email. Try again in an hour.", status=429, field="detail")
    code = _new_code()
    with transaction.atomic():
        # Only the newest code counts.
        SignupCode.objects.filter(email__iexact=email, used_at__isnull=True).update(expires_at=timezone.now())
        pending = SignupCode.objects.create(
            email=email, full_name=full_name, password_hash=password_hash,
            code_hash=_hash(email, code), expires_at=timezone.now() + CODE_TTL,
        )
    if not send_code_email(email=email, code=code):
        raise SignupError("We could not send the code. Check the email address, or try again in a minute.", status=503, field="detail")
    return pending


def start_signup(*, email: str, password: str, full_name: str = "") -> SignupCode:
    """email and password are already validated (RegisterSerializer)."""
    return _issue(email, full_name, make_password(password))


def resend_code(email: str) -> None:
    """Quiet when there is nothing to resend, so this cannot be used to probe emails."""
    email = User.objects.normalize_email(email)
    latest = SignupCode.objects.filter(email__iexact=email, used_at__isnull=True).first()
    if latest is None or latest.created_at < timezone.now() - timedelta(hours=24):
        return
    if latest.created_at > timezone.now() - RESEND_AFTER:
        raise SignupError("A code was sent a moment ago. Give it 30 seconds before asking again.", status=429, field="detail")
    _issue(latest.email, latest.full_name, latest.password_hash)


def verify_signup(*, email: str, code: str) -> tuple[User, Workspace]:
    email = User.objects.normalize_email(email)
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    # A wrong try must be counted even though it ends in an error, so the count is saved
    # in its own transaction and the error raised after it commits.
    with transaction.atomic():
        pending = (
            SignupCode.objects.select_for_update()
            .filter(email__iexact=email, used_at__isnull=True, expires_at__gt=timezone.now())
            .first()
        )
        error = _check(pending, code)
        if error is None:
            pending.used_at = timezone.now()
            pending.save(update_fields=["used_at"])
            return _activate(pending)
    raise SignupError(error)


def _check(pending: SignupCode | None, code: str) -> str | None:
    if pending is None:
        return "This code has expired. Ask for a new one."
    if pending.attempts >= MAX_ATTEMPTS:
        return "Too many wrong tries. Ask for a new code."
    if len(code) == 6 and hmac.compare_digest(pending.code_hash, _hash(pending.email, code)):
        return None
    pending.attempts += 1
    pending.save(update_fields=["attempts"])
    left = MAX_ATTEMPTS - pending.attempts
    if not left:
        return "Too many wrong tries. Ask for a new code."
    return f"That code is not right. {left} {'try' if left == 1 else 'tries'} left."


def _activate(pending: SignupCode) -> tuple[User, Workspace]:
    user = User.objects.filter(email__iexact=pending.email).select_for_update().first()
    if user and user.has_usable_password():
        raise SignupError("That email already has an account. Sign in instead, or reset the password.", field="email")
    if user is None:
        user = User(email=pending.email)
    user.password = pending.password_hash
    if pending.full_name and not user.full_name:
        user.full_name = pending.full_name
    user.email_verified_at = user.email_verified_at or timezone.now()
    user.save()

    # Invited before signing up: the code proves the email, so turn on what they were
    # invited to instead of giving them a second, empty workspace.
    invited = Membership.objects.filter(user=user)
    if invited.exists():
        close_open_links(user)
        invited.update(is_active=True)
        return user, invited.select_related("workspace").order_by("id").first().workspace
    return user, own_workspace(user)


def close_open_links(user: User) -> None:
    """Set-password links still open for an account its real owner has just claimed. An
    invite can go by SMS to whatever number the admin typed, so leaving it open would let
    that number set a new password on the account."""
    from apps.tenancy.models import MemberInvite

    MemberInvite.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())


def own_workspace(user: User) -> Workspace:
    local = user.email.split("@")[0]
    display = (user.full_name.split()[0] if user.full_name else local).strip()
    base = slugify(local)[:40] or "workspace"
    slug, n = base, 2
    while Workspace.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    ws = Workspace.objects.create(slug=slug, name=f"{display}'s workspace")
    Membership.objects.create(user=user, workspace=ws, role=ADMIN, is_active=True)
    return ws
