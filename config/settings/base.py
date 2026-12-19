import json
import os
from pathlib import Path

from celery.schedules import crontab
from csp.constants import NONE, SELF

from .env import csv, required

BASE_DIR = Path(__file__).resolve().parents[2]

SECRET_KEY = required("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = csv("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = csv("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "csp",
    "rest_framework",
    "apps.core",
    "apps.audit",
    "apps.institution",
    "apps.accounts",
    "apps.notifications",
    "apps.helpdesk",
    "apps.knowledge",
    "apps.ai",
    "apps.assistant",
    "apps.triage",
    "apps.reports",
]

MIDDLEWARE = [
    "apps.core.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "csp.middleware.CSPMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.notifications.context.unread_count",
            ]
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": required("MYSQL_DATABASE"),
        "USER": required("MYSQL_USER"),
        "PASSWORD": required("MYSQL_PASSWORD"),
        "HOST": os.environ.get("MYSQL_HOST", "mysql"),
        "PORT": os.environ.get("MYSQL_PORT", "3306"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "charset": "utf8mb4",
            "connect_timeout": 5,
            "isolation_level": "read committed",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Used for links in emails, so they never depend on a request's Host header.
SITE_URL = required("SITE_URL").rstrip("/")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "helpdesk@localhost")

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379")
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{REDIS_URL}/1",
        "OPTIONS": {
            "SOCKET_CONNECT_TIMEOUT": 1,
            "SOCKET_TIMEOUT": 1,
            # A cache outage must not take the portal down.
            "IGNORE_EXCEPTIONS": True,
        },
    }
}
# Sessions live in MySQL only: a Redis outage neither slows signed-in pages nor leaves a
# signed-out session behind in the cache.
SESSION_ENGINE = "django.contrib.sessions.backends.db"

CELERY_BROKER_URL = f"{REDIS_URL}/0"
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "notifications"
CELERY_TASK_ROUTES = {
    "apps.knowledge.tasks.process_due": {"queue": "documents"},
    "apps.assistant.tasks.answer": {"queue": "chat"},
    "apps.assistant.tasks.warm_up": {"queue": "chat"},
    "apps.triage.tasks.draft": {"queue": "analysis"},
    "apps.triage.tasks.search": {"queue": "analysis"},
    "apps.triage.tasks.analyse_due": {"queue": "analysis"},
}
CELERY_BEAT_SCHEDULE = {
    "clear-expired-sessions": {
        "task": "apps.accounts.tasks.clear_expired_sessions",
        "schedule": crontab(hour=3, minute=0),
    },
    "sweep-notifications": {
        "task": "apps.notifications.tasks.sweep",
        "schedule": 60.0,
        # Runs missed during an outage are not worth repeating.
        "options": {"expires": 50},
    },
    "close-late-answers": {
        "task": "apps.assistant.tasks.close_late",
        "schedule": 60.0,
        "options": {"expires": 50},
    },
    "sweep-triage": {
        "task": "apps.triage.tasks.sweep",
        "schedule": 60.0,
        "options": {"expires": 50},
    },
    "sweep-documents": {
        "task": "apps.knowledge.tasks.sweep",
        "schedule": 60.0,
        "options": {"expires": 50},
    },
    "close-expired-queries": {
        "task": "apps.helpdesk.tasks.close_expired_queries",
        "schedule": crontab(minute=15),
    },
}
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": 2,
    # A worker with several queues empties them in the order given on its command line.
    "queue_order_strategy": "priority",
}

CHROMA_HOST = os.environ.get("CHROMA_HOST", "chroma")
CHROMA_PORT = 8000
CHROMA_PREFIX = os.environ.get("CHROMA_PREFIX", "chunks")
# Exact model revisions, shared with scripts/download_models.py.
_MODELS = json.loads((BASE_DIR / "config/models.json").read_text())
EMBEDDING_MODEL, RERANKER_MODEL = _MODELS["embedding"], _MODELS["reranker"]
MODEL_DIR = os.environ.get("MODEL_DIR", "/models")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434")

# Passages scored by the reranker for each question. This is most of the wait on a CPU.
RERANK_CANDIDATES = int(os.environ.get("RERANK_CANDIDATES", "10"))
EVIDENCE_PASSAGES = 5
# Below this score a passage is not evidence. Chosen on the tuning set in evaluation/.
EVIDENCE_THRESHOLD = 0.03
CHAT_LIMIT_PER_HOUR = 40
# Drafts and document searches together, for each staff member.
STAFF_AI_LIMIT_PER_HOUR = 60
# A question still open after this long is closed as failed.
CHAT_DEADLINE_SECONDS = 240

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.ApprovedUserBackend"]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
PASSWORD_RESET_TIMEOUT = 60 * 60
SESSION_COOKIE_AGE = 12 * 60 * 60

# Failures allowed per window. Many students share one campus address, so the limit for an
# address alone is much higher than the limit for one account from that address.
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_LIMIT_ACCOUNT_AND_IP = 5
LOGIN_LIMIT_ACCOUNT = 20
LOGIN_LIMIT_IP = 100
REQUEST_WINDOW_SECONDS = 60 * 60
# Reset and verification emails.
EMAIL_LIMIT_ACCOUNT = 3
EMAIL_LIMIT_IP = 60
QUERY_LIMIT_PER_DAY = 20
EMAIL_VERIFICATION_TIMEOUT = 3 * 24 * 60 * 60
REGISTER_LIMIT_IP = 300
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
CELERY_TIMEZONE = TIME_ZONE
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", BASE_DIR / "staticfiles"))
STATICFILES_DIRS = [BASE_DIR / "static"]
# Never exposed by URL: files are only served through permission-checked views.
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.core.authentication.SessionAuth"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "apps.core.api.exception_handler",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    # Exports use ?format=csv or xlsx themselves.
    "URL_FORMAT_OVERRIDE": None,
}

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": [SELF],
        "img-src": [SELF, "data:"],
        "object-src": [NONE],
        "base-uri": [NONE],
        "form-action": [SELF],
        "frame-ancestors": [NONE],
    }
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.core.logging.RequestIdFilter"}},
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s",
        }
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["request_id"],
            "formatter": "json",
        }
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    # One line per request to Chroma says nothing useful.
    "loggers": {"httpx": {"level": "WARNING"}},
}
