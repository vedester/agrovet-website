"""Local development settings. in development.py"""

import os
import urllib.parse
from .base import *  # noqa: F403

DEBUG = True

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key")

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

# Keep HTTPS redirects off on local HTTP runserver
SECURE_SSL_REDIRECT = False

# # --- Database (Supabase Transaction Pooler) ---
# raw_db_url = os.environ.get("DATABASE_URL")
# if raw_db_url:
#   parsed = urllib.parse.urlparse(raw_db_url)
#   DATABASES = {
#     "default": {
#         "ENGINE": "django.db.backends.postgresql",
#         "NAME": parsed.path.lstrip("/") or "postgres",
#         "USER": urllib.parse.unquote(parsed.username or ""),
#         "PASSWORD": urllib.parse.unquote(parsed.password or ""),
#         "HOST": parsed.hostname,
#         "PORT": str(parsed.port or 6543),
#         "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
#         "DISABLE_SERVER_SIDE_CURSORS": True,
#         "OPTIONS": {
#             "sslmode": os.environ.get("DB_SSLMODE", "require"),
#         },
#     }
# }

# --- Database (Local development by default) ---
# raw_db_url = os.environ.get("DATABASE_URL")

# if raw_db_url:
#     parsed = urllib.parse.urlparse(raw_db_url)

#     DATABASES = {
#         "default": {
#             "ENGINE": "django.db.backends.postgresql",
#             "NAME": parsed.path.lstrip("/") or "postgres",
#             "USER": urllib.parse.unquote(parsed.username or ""),
#             "PASSWORD": urllib.parse.unquote(parsed.password or ""),
#             "HOST": parsed.hostname,
#             "PORT": str(parsed.port or 6543),
#             "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "0")),
#             "DISABLE_SERVER_SIDE_CURSORS": True,
#             "OPTIONS": {
#                 "sslmode": os.environ.get("DB_SSLMODE", "require"),
#             },
#         }
#     }
# else:

DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# # --- Supabase Storage ---
# SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
# SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET", "media")
# SUPABASE_PUBLISHABLE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
# SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")

# Use SMTP when credentials are configured; otherwise print emails locally.
HAS_SMTP_CREDENTIALS = bool(
    os.environ.get("EMAIL_HOST_USER", "").strip()
    and os.environ.get("EMAIL_HOST_PASSWORD", "").strip()
)

EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
    if HAS_SMTP_CREDENTIALS
    else "django.core.mail.backends.console.EmailBackend"
)

EMAIL_HOST = os.environ.get("EMAIL_HOST", "smtp-relay.brevo.com").strip()
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "False").lower() == "true"
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = 10

DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "Agrovet Website <no-reply@localhost>",
).strip()
