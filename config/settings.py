"""Django settings for the fuel route planner."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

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

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Route plans are cached so a repeated request never hits the routing API again.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "fuel-route",
        "TIMEOUT": int(env("ROUTE_CACHE_SECONDS", 60 * 60 * 24)),
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
}

# --- Fuel route planner -------------------------------------------------------
FUEL_ROUTE = {
    # Free, keyless OSRM demo server. Point this at your own OSRM for production.
    "OSRM_URL": env("OSRM_URL", "https://router.project-osrm.org"),
    "OSRM_TIMEOUT": float(env("OSRM_TIMEOUT", 15)),
    # Only used when a location can't be resolved offline (street addresses).
    "NOMINATIM_URL": env("NOMINATIM_URL", "https://nominatim.openstreetmap.org"),
    "USER_AGENT": env("HTTP_USER_AGENT", "spotter-fuel-route/1.0 (assessment demo)"),
    "VEHICLE_RANGE_MILES": float(env("VEHICLE_RANGE_MILES", 500)),
    "MPG": float(env("VEHICLE_MPG", 10)),
    # How far off the route (straight line) a truck stop may be to count as "on the route".
    "MAX_DETOUR_MILES": float(env("MAX_DETOUR_MILES", 10)),
    # Fixed cost per fuel stop (driver time). 0 = cheapest fuel no matter how many stops.
    "STOP_PENALTY": float(env("STOP_PENALTY_USD", 10)),
    "FUEL_CSV": BASE_DIR / "data" / "fuel-prices-for-be-assessment.csv",
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"routing": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")}},
}
