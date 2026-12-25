import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEMO = os.getenv("KHATA_DEMO") == "1"
REQUIRE_MFA = os.getenv("KHATA_REQUIRE_MFA") == "1" and not DEMO
PRODUCTION = os.getenv("KHATA_PRODUCTION") == "1"
DEBUG = False
SECRET_KEY = os.getenv("KHATA_SECRET_KEY")
if PRODUCTION and (DEMO or not SECRET_KEY):
    raise RuntimeError("Production requires KHATA_SECRET_KEY and demo mode off")
if not SECRET_KEY:
    key = BASE_DIR / ".local-key"
    if not key.exists():
        with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(secrets.token_urlsafe(64))
    SECRET_KEY = key.read_text()

ALLOWED_HOSTS = os.getenv("KHATA_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "books",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "khata.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]
WSGI_APPLICATION = "khata.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / ("demo.sqlite3" if DEMO else "books.sqlite3"),
        "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 15},
    }
}
if os.getenv("KHATA_POSTGRES") == "1":
    if DEMO:
        raise RuntimeError("Demo data uses a separate SQLite database.")
    # psycopg reads the remaining connection options from libpq (PGHOST, PGUSER, etc.).
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["PGDATABASE"],
        "CONN_MAX_AGE": 0,
    }
if PRODUCTION and not os.getenv("KHATA_HOSTS"):
    raise RuntimeError("Configure KHATA_HOSTS explicitly.")
if os.getenv("KHATA_TRUST_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + v}
    for v in [
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
        "UserAttributeSimilarityValidator",
    ]
]
TIME_ZONE = "Asia/Kathmandu"
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
WHITENOISE_USE_FINDERS = not PRODUCTION
WHITENOISE_AUTOREFRESH = not PRODUCTION
SESSION_COOKIE_NAME = "khata_demo" if DEMO else "khata_session"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = PRODUCTION
SECURE_HSTS_SECONDS = 31536000 if PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = PRODUCTION and os.getenv("KHATA_HSTS_SUBDOMAINS") == "1"
SECURE_HSTS_PRELOAD = SECURE_HSTS_INCLUDE_SUBDOMAINS and os.getenv("KHATA_HSTS_PRELOAD") == "1"
SESSION_COOKIE_AGE = 28800
CSRF_COOKIE_HTTPONLY = True
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
SECURE_REFERRER_POLICY = "same-origin"

IDLE_MINUTES = int(os.environ.get("KHATA_IDLE_MINUTES", "30"))

CLAMD_SOCKET = os.getenv("KHATA_CLAMD_SOCKET", "")
if not 1 <= IDLE_MINUTES <= 480:
    raise RuntimeError("Choose KHATA_IDLE_MINUTES between 1 and 480.")

# Explicit opt-in. Mail is delivered only by the separate queue worker.
MAIL_ENABLED = os.getenv("KHATA_MAIL_ENABLED") == "1" and not DEMO
EMAIL_HOST = os.getenv("KHATA_SMTP_HOST", "")
EMAIL_PORT = int(os.getenv("KHATA_SMTP_PORT") or "587")
EMAIL_HOST_USER = os.getenv("KHATA_SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("KHATA_SMTP_PASSWORD", "")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("KHATA_MAIL_FROM", "")
SECURITY_MAIL = os.getenv("KHATA_SECURITY_MAIL", "")
