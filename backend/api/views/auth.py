"""Sign-up, sign-in, sign-out and the current user.

* Email is the username; it is validated and normalised by the service
  layer before any lookup. Passwords are only ever handed to the hasher.
* Every state-changing auth endpoint enforces CSRF, even when signed out.
* Sign-in is limited per IP (throttle scope ``login``) and per account
  (database lockout after repeated failures). Wrong email, wrong password and
  deactivated account all give the same answer, so sign-in cannot be used to
  discover accounts.
* A successful sign-in rotates the session id (no session fixation).
"""

from __future__ import annotations

from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import User, UserAvatar
from accounts.services import lockout
from accounts.services.registration import normalize_email, register_user

from ..errors import error_body
from ..permissions import CsrfProtected
from ..presenters import me_dict
from ..serializers import CsrfSerializer, LoginSerializer, MeSerializer, SignupSerializer
from .base import AthenaView, docs, render, validated

TAGS = ["auth"]
INVALID_CREDENTIALS = "Email or password is incorrect."
LOCKED_MESSAGE = "Too many failed sign-in attempts. Try again later."


def me_response(user: User, *, status_code: int = 200) -> Response:
    avatar = UserAvatar.objects.filter(user=user).only("user_id", "version").first()
    return render(MeSerializer, me_dict(user, avatar), status=status_code)


def locked_response(seconds: int) -> Response:
    return Response(
        error_body("locked_out", LOCKED_MESSAGE),
        status=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(seconds)},
    )


def invalid_credentials_response() -> Response:
    return Response(
        error_body("invalid_credentials", INVALID_CREDENTIALS),
        status=status.HTTP_400_BAD_REQUEST,
    )


def start_session(request, user: User) -> None:
    """Django ``login`` rotates the session key and CSRF token."""
    login(request._request, user, backend="django.contrib.auth.backends.ModelBackend")


class CsrfView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @docs(
        summary="Get a CSRF token (also set as the csrftoken cookie)",
        responses={200: CsrfSerializer},
        errors=(),
        tags=TAGS,
    )
    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        return render(CsrfSerializer, {"csrf_token": get_token(request._request)})


class SignupView(APIView):
    permission_classes = [CsrfProtected]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "signup"

    @docs(
        summary="Create an account and sign in. The very first account becomes Admin.",
        request=SignupSerializer,
        responses={201: MeSerializer},
        errors=(400, 403, 409, 429),
        tags=TAGS,
    )
    def post(self, request):
        data = validated(SignupSerializer, request)
        user = register_user(
            email=data["email"], password=data["password"], display_name=data["name"]
        )
        start_session(request, user)
        return me_response(user, status_code=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [CsrfProtected]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    @docs(
        summary="Sign in with email and password",
        request=LoginSerializer,
        responses={200: MeSerializer},
        errors=(400, 403, 429),
        tags=TAGS,
    )
    def post(self, request):
        data = validated(LoginSerializer, request)
        email = normalize_email(data["email"])
        seconds = lockout.locked_for(email)
        if seconds:
            return locked_response(seconds)
        user = authenticate(request._request, username=email, password=data["password"])
        if user is None:
            seconds = lockout.record_failure(email)
            return locked_response(seconds) if seconds else invalid_credentials_response()
        lockout.clear(email)
        start_session(request, user)
        return me_response(user)


class LogoutView(APIView):
    permission_classes = [CsrfProtected]

    @docs(summary="Sign out", responses={204: None}, errors=(403,), tags=TAGS)
    def post(self, request):
        logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(AthenaView):
    @docs(summary="The signed-in user", responses={200: MeSerializer}, tags=TAGS)
    def get(self, request):
        return me_response(self.actor_full())

    def actor_full(self) -> User:
        return User.objects.get(pk=self.actor().pk)
