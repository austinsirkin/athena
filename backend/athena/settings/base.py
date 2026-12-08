"""Settings shared by every environment. Secure by default; env-driven."""

from __future__ import annotations

from pathlib import Path

from athena.config import crypto, env
from athena.config.database import postgres_config

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = env.get_str("DJANGO_SECRET_KEY")
DEBUG = env.get_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env.get_list("DJANGO_ALLOWED_HOSTS", ["127.0.0.1", "localhost"])
CSRF_TRUSTED_ORIGINS = env.get_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS", ["https://127.0.0.1", "https://localhost"]
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "drf_spectacular",
    "core",
    "audit",
    "tagging",
    "attributes",
    "accounts",
    "projects",
    "cases",
    "api",
]

AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "athena.urls"
WSGI_APPLICATION = "athena.wsgi.application"
ASGI_APPLICATION = "athena.asgi.application"

# Built React app (copied in by the athena_app image). Its index.html is the
# SPA shell and its assets are served by WhiteNoise.
FRONTEND_DIST_DIR = Path(env.get_str("ATHENA_FRONTEND_DIST", str(BASE_DIR / "frontend_dist")))

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {"default": postgres_config()}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Argon2id first (OWASP recommendation); the others only verify legacy hashes
# and are upgraded to Argon2 on the user's next login.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = Path(env.get_str("DJANGO_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STATICFILES_DIRS = [FRONTEND_DIST_DIR] if FRONTEND_DIST_DIR.is_dir() else []
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
# User uploads (e.g. avatars). Mounted as a volume in Kubernetes.
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env.get_str("DJANGO_MEDIA_ROOT", str(BASE_DIR / "media")))
DATA_UPLOAD_MAX_MEMORY_SIZE = env.get_int("DJANGO_UPLOAD_MAX_BYTES", 5 * 1024 * 1024, minimum=1)
FILE_UPLOAD_MAX_MEMORY_SIZE = DATA_UPLOAD_MAX_MEMORY_SIZE

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["api.authentication.AthenaSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["api.permissions.ActiveUser"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    # JSON only: form posts are what cross-site forms can send.
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "api.errors.exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env.get_str("ATHENA_RATE_ANON", "60/min"),
        "user": env.get_str("ATHENA_RATE_USER", "600/min"),
        "login": env.get_str("ATHENA_RATE_LOGIN", "10/min"),
        "signup": env.get_str("ATHENA_RATE_SIGNUP", "20/hour"),
    },
    # Number of trusted reverse proxies in front of the app, so per-IP limits
    # use the real client address from X-Forwarded-For. Unset = REMOTE_ADDR.
    "NUM_PROXIES": env.get_int("DJANGO_NUM_PROXIES", 0, minimum=0) or None,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Athena API",
    "DESCRIPTION": (
        "Case management API. Session cookie auth; send the csrftoken cookie value as "
        "X-CSRFToken on every POST, PUT, PATCH and DELETE. Errors are "
        '{"code", "message", "field_errors"?}. Only public ids appear in payloads.'
    ),
    "VERSION": "1",
    "SCHEMA_PATH_PREFIX": "/api/v1",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "SERVE_AUTHENTICATION": [],
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "RoleEnum": "accounts.models.Role",
        "EntityTypeEnum": "core.entities.EntityType",
    },
}

# Shared cache for rate limits, so limits hold across every app pod. The
# table is created by the api app's migration.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "athena_cache",
    }
}

# Per-account sign-in lockout (accounts.services.lockout).
ATHENA_LOGIN_MAX_FAILURES = env.get_int("ATHENA_LOGIN_MAX_FAILURES", 5, minimum=1)
ATHENA_LOGIN_WINDOW_SECONDS = env.get_int("ATHENA_LOGIN_WINDOW_SECONDS", 15 * 60, minimum=1)
ATHENA_LOGIN_LOCK_SECONDS = env.get_int("ATHENA_LOGIN_LOCK_SECONDS", 15 * 60, minimum=1)

# --- Encryption keys ----------------------------------------------------------
# Field-level encryption of PII and other sensitive values (Fernet keys,
# newest first) and the separate key for blind search indexes.
ATHENA_FIELD_ENCRYPTION_KEYS = crypto.field_encryption_keys()
ATHENA_SEARCH_HMAC_KEY = crypto.search_hmac_key()

# --- Security hardening -----------------------------------------------------
# The app serves HTTPS itself (Gunicorn TLS), so cookies are Secure and HSTS
# is on by default. Behind a TLS-terminating proxy, set
# DJANGO_TRUST_X_FORWARDED_PROTO=true.
SECURE_SSL_REDIRECT = env.get_bool("DJANGO_SECURE_SSL_REDIRECT", False)
SESSION_COOKIE_SECURE = env.get_bool("DJANGO_SECURE_COOKIES", True)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_HSTS_SECONDS = env.get_int("DJANGO_HSTS_SECONDS", 31536000, minimum=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
if env.get_bool("DJANGO_TRUST_X_FORWARDED_PROTO", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = env.get_int("DJANGO_SESSION_SECONDS", 8 * 60 * 60, minimum=60)
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- Logging: structured-ish, to stdout for the container runtime ----------
LOG_LEVEL = env.get_choice(
    "DJANGO_LOG_LEVEL", ("debug", "info", "warning", "error", "critical"), "info"
).upper()
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {"stdout": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["stdout"], "level": LOG_LEVEL},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
        # Request logs can echo URLs and bodies; keep them to warnings.
        "django.request": {"level": "WARNING"},
    },
}

ATHENA_VERSION = env.get_str("ATHENA_VERSION", "0.1.0")
