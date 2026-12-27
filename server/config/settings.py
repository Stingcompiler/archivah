"""Settings. Development works with no configuration; production fails fast without it."""

import os
from pathlib import Path

from celery.schedules import crontab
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
    "django.contrib.postgres",
    "django.contrib.sessions",
    "rest_framework",
    "core",
    "links",
    "payments",
    "documents",
    "accounts",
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
        "OPTIONS": {"connect_timeout": 5},
    }
}
# Rate limits count in this cache, so production with several processes needs a shared one.
if redis := os.environ.get("ARCHIVAH_REDIS_URL"):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": redis}}

# Celery carries "look at the jobs table now". Without a broker, jobs wait for `manage.py run_jobs`.
CELERY_BROKER_URL = os.environ.get("ARCHIVAH_REDIS_URL", "")
if not DEBUG and not CELERY_BROKER_URL:
    raise ImproperlyConfigured("ARCHIVAH_REDIS_URL is required in production")
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_IGNORE_RESULT = True
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
CELERY_TASK_ACKS_LATE = True
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    "sweep": {"task": "core.tasks.sweep", "schedule": 20.0},
    "nightly": {"task": "core.tasks.nightly", "schedule": crontab(hour=1, minute=30)},
}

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
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.auth.DeviceSessionAuthentication", "links.keys.KeyAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "core.errors.handler",
    # How many of our own proxies stand before the app. The rate limits need the visitor's address, not a proxy's.
    "NUM_PROXIES": int(os.environ.get("ARCHIVAH_PROXIES", "1")),
    "DEFAULT_THROTTLE_RATES": {
        "login_address": "30/min",
        "login_name": "10/min",
        "api_key": "600/min",
        "public_read": "60/min",
        "public_write": "20/min",
        "signup": "5/hour",
    },
}

# Alerts to whoever runs the server (core/watch.py). Never to customers, and never with their data.
SITE = os.environ.get("ARCHIVAH_SITE", "http://localhost:8080")
WATCH = {
    "EMAILS": [e.strip() for e in os.environ.get("ARCHIVAH_ALERT_EMAILS", "").split(",") if e.strip()],
    "URL": os.environ.get("ARCHIVAH_ALERT_URL", ""),  # receives {"text": "…"} as Slack and Mattermost expect it
    "HEARTBEAT_URL": os.environ.get("ARCHIVAH_HEARTBEAT_URL", ""),  # called after each good round
    "STATE": Path(os.environ.get("ARCHIVAH_WATCH_STATE", str(BASE_DIR.parent / ".local" / "watch.json"))),
}
DEFAULT_FROM_EMAIL = os.environ.get("ARCHIVAH_SMTP_FROM", "archivah@localhost")
SMTP_PORT = int(os.environ.get("ARCHIVAH_SMTP_PORT", "587"))
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": os.environ.get("ARCHIVAH_SMTP_HOST", "localhost"),
            "port": SMTP_PORT,
            "username": os.environ.get("ARCHIVAH_SMTP_USER", ""),
            "password": os.environ.get("ARCHIVAH_SMTP_PASSWORD", ""),
            # Port 465 speaks TLS from its first word. The others begin plain and are asked to change.
            "use_ssl": SMTP_PORT == 465,
            "use_tls": SMTP_PORT != 465 and os.environ.get("ARCHIVAH_SMTP_TLS", "1") == "1",
            "timeout": 10,
        },
    }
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
    "LIST_PAGE": 50,
    "INVITATION_DAYS": 7,
    "PUBLIC_FILE_BYTES": 5 * 1024 * 1024,
    "PUBLIC_TICKET_SECONDS": 60 * 60,
    # Reading engines, first and optional second (A11): llama-server addresses on this machine or network.
    # Empty means no automatic reading: people type the values.
    "OCR_URL": os.environ.get("ARCHIVAH_OCR_URL", ""),
    "OCR_NAME": os.environ.get("ARCHIVAH_OCR_NAME", "nuqta-0.8b"),
    # The size a page is read at. Smaller is much faster without a graphics card, and misses a few more digits
    # (the measurements are in docs/PROGRESS.md).
    "OCR_PIXELS": int(os.environ.get("ARCHIVAH_OCR_PIXELS", "2400000")),
    "OCR_SECOND_URL": os.environ.get("ARCHIVAH_OCR_SECOND_URL", ""),
    "OCR_SECOND_NAME": os.environ.get("ARCHIVAH_OCR_SECOND_NAME", ""),
    "OCR_EXTERNAL": os.environ.get("ARCHIVAH_OCR_EXTERNAL", "") == "1",  # the engine is outside this server (R6)
    # Gate G3: self sign-up stays closed until the owner sets prices and opens it.
    "SELF_SIGNUP": os.environ.get("ARCHIVAH_SELF_SIGNUP", "") == "1",
    "PLATFORM_TENANT": os.environ.get("ARCHIVAH_PLATFORM_TENANT", ""),  # whose bank account receives top-ups
    "UNIT_PRICE_MINOR": int(os.environ.get("ARCHIVAH_UNIT_PRICE_MINOR", "0")),
    "FREE_UNITS": int(os.environ.get("ARCHIVAH_FREE_UNITS", "0")),
    "INDIVIDUAL_KEEP_DAYS": int(os.environ.get("ARCHIVAH_INDIVIDUAL_KEEP_DAYS", "7")),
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
