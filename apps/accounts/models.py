from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email), **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password, **extra):
        extra.update(is_staff=True, is_superuser=True, is_platform_owner=True)
        return self._create(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """
    Email login. No role field on purpose: roles live on Membership so one
    person can be an admin in one workspace and door staff in another.
    """

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True, help_text="E.164, used for SMS invites to staff")
    is_platform_owner = models.BooleanField(default=False, help_text="Can create workspaces. Cannot read their guest data.")
    email_verified_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When the email was proven: a sign-up code, or Google or Apple vouching for it.",
    )
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    def __str__(self):
        return self.full_name or self.email

    @property
    def initials(self):
        parts = [p for p in self.full_name.split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or self.email[:2].upper()


class SignupCode(models.Model):
    """
    A sign-up waiting for its 6-digit email code. Nothing else exists yet: the user,
    the workspace and any invited memberships are only touched once the code is right,
    so typing someone else's email into the sign-up form gets you nowhere.
    The code and the chosen password are stored hashed, never in plain text.
    """

    email = models.EmailField(db_index=True)
    full_name = models.CharField(max_length=120, blank=True)
    password_hash = models.CharField(max_length=128)
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Sign-up code for {self.email}"


class SocialLogin(models.Model):
    """
    A Google or Apple identity tied to an Epeey account. Found by the provider's stable
    user id (`subject`), never by email: an email can change at the provider, and Apple
    may hand out a private relay address.
    """

    GOOGLE, APPLE = "google", "apple"
    PROVIDERS = [(GOOGLE, "Google"), (APPLE, "Apple")]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="social_logins")
    provider = models.CharField(max_length=10, choices=PROVIDERS)
    subject = models.CharField(max_length=255)
    email = models.EmailField(blank=True, help_text="The email the provider gave at the last sign-in")
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "subject"], name="unique_social_identity"),
            models.UniqueConstraint(fields=["user", "provider"], name="one_social_login_per_provider"),
        ]

    def __str__(self):
        return f"{self.get_provider_display()} for {self.user}"
