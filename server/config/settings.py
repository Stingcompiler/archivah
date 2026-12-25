"""Settings. Development works with no configuration; production fails fast without it."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("ARCHIVAH_ENV", "development") != "production"


def env(name: str, development: str) -> str:
    value = os.environ.get(name)
    if value is None:
        if not DEBUG:
            raise ImproperlyConfigured(f"{name} is required in production")
        return development
    return value


SECRET_KEY = env("ARCHIVAH_SECRET_KEY", "development-only-key-not-for-production-use-0123456789")
ALLOWED_HOSTS = env("ARCHIVAH_HOSTS", "localhost,127.0.0.1").split(",")
CSRF_TRUSTED_ORIGINS = [o for o in env("ARCHIVAH_ORIGINS", "http://localhost:8080").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "core",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
APPEND_SLASH = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("ARCHIVAH_DB_NAME", "archivah"),
        "USER": env("ARCHIVAH_DB_USER", "archivah"),
        "PASSWORD": env("ARCHIVAH_DB_PASSWORD", ""),
        "HOST": env("ARCHIVAH_DB_HOST", "127.0.0.1"),
        "PORT": env("ARCHIVAH_DB_PORT", "54330"),
        "CONN_MAX_AGE": 60,
    }
}
# Rate limits count in this cache, so production with several processes needs a shared one.
if redis := os.environ.get("ARCHIVAH_REDIS_URL"):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": redis}}

AUTH_USER_MODEL = "core.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30  # field staff may stay offline for days
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True  # the app reads the token from GET /session
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.auth.DeviceSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "core.errors.handler",
    "NUM_PROXIES": 1,
    "DEFAULT_THROTTLE_RATES": {"login_address": "30/min", "login_name": "10/min"},
}

LANGUAGE_CODE = "ar"
TIME_ZONE = "UTC"  # stored and sent as UTC, shown in the device's zone
USE_TZ = True

MEDIA_ROOT = Path(env("ARCHIVAH_MEDIA", str(BASE_DIR / "media")))
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024  # one upload part, or one sync batch

ARCHIVAH = {
    "UPLOAD_PART_BYTES": 1024 * 1024,
    "UPLOAD_MAX_BYTES": 25 * 1024 * 1024,
    "IMAGE_MAX_PIXELS": 50_000_000,
    "FILE_LINK_SECONDS": 300,
    "SYNC_BATCH_MAX": 100,
    "SYNC_PAGE": 200,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "safe": {"()": "config.logs.SafeFormatter", "format": "{asctime} {levelname} {name} {message}", "style": "{"}
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "safe"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        # In development this logger would print query values.
        "django.db.backends": {"level": "WARNING"},
    },
}
