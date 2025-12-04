"""
Django settings for project project.

This file integrates configurations for Multi-Tenancy (accounts), 
Asynchronous Tasks (Celery/Redis), and Real-Time (Channels/ASGI).
"""

from pathlib import Path
import os

import dj_database_url

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# --- CORE SETTINGS ---
SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-(u7*wz13o3!#g)wm^u(ys*_e#^=ehc)ws4+i$g^_w$97zt$y!!')
DEBUG = os.environ.get('DEBUG', 'True') == 'True'
ALLOWED_HOSTS = ['*'] 

# --- APPLICATION DEFINITION ---
INSTALLED_APPS = [
    # Django Core (Keep this first)
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third-Party (Required for API, Autonomous Engine, and Real-Time)
    'rest_framework',
    'rest_framework.authtoken',
    'corsheaders',
    'django_celery_results',
    'channels',               # Django Channels for WebSocket support
    'channels_redis',         # Redis Channel Layer backend

    # Local Apps (The core business logic)
    'accounts',
    'lead',
    'campaign',
    'interaction',
]
MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # ← Added here
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "project.urls"


# --- TEMPLATES CONFIGURATION (FIX for admin.E403) ---
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [], 
        "APP_DIRS": True, # CRITICAL: Allows Django to find Admin templates
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "project.wsgi.application"


# --- ASGI / CHANNELS CONFIGURATION ---
ASGI_APPLICATION = "project.asgi.application" 

CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.pubsub.RedisChannelLayer',
        'CONFIG': {
            "hosts": [(os.environ.get('REDIS_HOST', 'localhost'), 6379)],
        },
    },
}

CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000", # Example frontend URL
    "http://127.0.0.1:3000",
    # Add your production domain here
]

# project/settings.py

DATABASES = {
    'default': dj_database_url.config(
        default=os.environ.get('DATABASE_URL', 'postgres://matthew_yiga:Matthew!$2005@127.0.0.1:5432/leadgenius'),
        conn_max_age=600,   # Reuse database connections for efficiency
        ssl_require=True    # Render requires SSL
    )
}

# --- DATABASE (PostgreSQL) ---
# DATABASES = {
#     'default': {
#         'ENGINE': 'django.db.backends.postgresql',
#         'NAME': os.environ.get('POSTGRES_DB', 'leadgenius'),
#         'USER': os.environ.get('POSTGRES_USER', 'matthew_yiga'),
#         'PASSWORD': os.environ.get('POSTGRES_PASSWORD', 'Matthew!$2005'),
#         'HOST': os.environ.get('POSTGRES_HOST', '127.0.0.1'),  # <-- CRITICAL CHANGE
#         'PORT': os.environ.get('POSTGRES_PORT', '5432'),
#     }
# }

# --- PASSWORD VALIDATION (Standard Django) ---
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",},
]


# --- DJANGO REST FRAMEWORK (DRF) CONFIGURATION ---
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.TokenAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.LimitOffsetPagination',
    'PAGE_SIZE': 50
}


# --- CELERY CONFIGURATION (The Autonomous Engine) ---
CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', 'redis://localhost:6379/0')
CELERY_RESULT_BACKEND = 'django-db' # Stores task status/results in the PostgreSQL DB
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'Australia/Sydney'


# --- EMAIL CONFIGURATION (Required for Campaign execution) ---
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = os.environ.get('EMAIL_PORT', 587)
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', True)
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', 'your-smtp-username')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', 'your-smtp-password')


# --- INTERNATIONALIZATION ---
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Australia/Sydney"
USE_I18N = True
USE_TZ = True


# --- STATIC FILES ---
STATIC_URL = "static/"

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"