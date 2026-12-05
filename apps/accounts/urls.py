from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    ForgotPasswordView,
    InviteView,
    MeView,
    PasswordChangeView,
    RegisterResendView,
    RegisterVerifyView,
    RegisterView,
    SocialConfigView,
    SocialConnectView,
    SocialSignInView,
    ThrottledTokenView,
)

urlpatterns = [
    path("auth/token/", ThrottledTokenView.as_view(), name="token"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/register/", RegisterView.as_view(), name="register"),
    path("auth/register/verify/", RegisterVerifyView.as_view(), name="register-verify"),
    path("auth/register/resend/", RegisterResendView.as_view(), name="register-resend"),
    path("auth/social/config/", SocialConfigView.as_view(), name="social-config"),
    path("auth/social/<str:provider>/", SocialSignInView.as_view(), name="social-sign-in"),
    path("auth/forgot/", ForgotPasswordView.as_view(), name="forgot"),
    path("me/", MeView.as_view(), name="me"),
    path("me/social/<str:provider>/", SocialConnectView.as_view(), name="social-connect"),
    path("me/password/", PasswordChangeView.as_view(), name="password-change"),
    path("invites/<uuid:token>/", InviteView.as_view(), name="invite"),
]
