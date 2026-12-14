"""Isolated test settings, usable without a production .env."""
import os
from pathlib import Path
import environ

environ.Env.read_env(Path(__file__).resolve().parents[1] / ".env.test")

os.environ.setdefault("SECRET_KEY", "patient-scheduler-tests-only")
os.environ.setdefault("DATABASE_URL", "postgresql://scheduler_app:test-password@localhost/patient_scheduler")

from infra.settings import *  # noqa: F403,E402

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
CSRF_COOKIE_SECURE = False
SESSION_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Test credentials are independent of production DATABASE_URL.
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": os.getenv("TEST_DB_NAME", "patient_scheduler"),
    "USER": os.getenv("TEST_DB_USER", "scheduler_app"),
    "PASSWORD": os.getenv("TEST_DB_PASSWORD", "test-password"),
    "HOST": os.getenv("TEST_DB_HOST", "localhost"),
    "PORT": os.getenv("TEST_DB_PORT", "5432"),
}}
if os.getenv("TEST_DATABASE_URL"):
    DATABASES = {"default": env.db("TEST_DATABASE_URL")}
