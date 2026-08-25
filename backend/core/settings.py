from decouple import config
from pathlib import Path
import os

# ─────────────────────────────────────────────────────────────────────────────
# Paths
# BASE_DIR resolves to: PepkorBank/backend/
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent


# ─────────────────────────────────────────────────────────────────────────────
# Security
# ─────────────────────────────────────────────────────────────────────────────
SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=True, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='*').split(',')


# ─────────────────────────────────────────────────────────────────────────────
# Custom User Model
# Must be declared before any auth-related config.
# ─────────────────────────────────────────────────────────────────────────────
AUTH_USER_MODEL = 'users.User'


# ─────────────────────────────────────────────────────────────────────────────
# Installed Applications
# ─────────────────────────────────────────────────────────────────────────────
INSTALLED_APPS = [
    # Django core
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third-party
    'rest_framework',

    # PepkorBank apps
    'users',
    'accounts',
    'transactions',
    'loans',
    'cards',
    'notifications',
    'banking',
    'dashboard',  
]


# ─────────────────────────────────────────────────────────────────────────────
# Middleware
# ─────────────────────────────────────────────────────────────────────────────
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]


# ─────────────────────────────────────────────────────────────────────────────
# URL Configuration
# ─────────────────────────────────────────────────────────────────────────────
ROOT_URLCONF = 'core.urls'


# ─────────────────────────────────────────────────────────────────────────────
# Templates
#
# DIRS tells Django to also look in backend/templates/ for templates.
# This is where base.html and all shared templates live.
#
# APP_DIRS: True means Django also checks <each_app>/templates/ automatically.
# Both are active simultaneously — no conflict.
#
# Why backend/templates/ and not frontend/?
# Django is a server-side framework. It renders HTML from within the backend
# process. Templates must be reachable by the Django process at runtime, which
# means they must live inside the backend/ directory tree.
# The frontend/ folder holds static design assets (CSS, icons, mockups) that
# are copied into backend/static/ when ready.
# ─────────────────────────────────────────────────────────────────────────────
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
            BASE_DIR / 'templates',   # backend/templates/
        ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'


# ─────────────────────────────────────────────────────────────────────────────
# Database
# SQLite for development. Will be swapped for MySQL in production.
# ─────────────────────────────────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}


# ─────────────────────────────────────────────────────────────────────────────
# Password Validation
# ─────────────────────────────────────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# ─────────────────────────────────────────────────────────────────────────────
# Internationalisation — South Africa
# ─────────────────────────────────────────────────────────────────────────────
LANGUAGE_CODE = 'en-gb'
TIME_ZONE = 'Africa/Johannesburg'
USE_I18N = True
USE_TZ = True


# ─────────────────────────────────────────────────────────────────────────────
# Static Files  (CSS, JS, images served by Django in development)
# ─────────────────────────────────────────────────────────────────────────────
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    BASE_DIR / 'static',  # backend/static/ for project-level static files
]


# ─────────────────────────────────────────────────────────────────────────────
# Media Files  (user uploads — profile pictures, documents)
# ─────────────────────────────────────────────────────────────────────────────
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'


# ─────────────────────────────────────────────────────────────────────────────
# Default Primary Key
# ─────────────────────────────────────────────────────────────────────────────
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# ─────────────────────────────────────────────────────────────────────────────
# Django REST Framework
# Session auth for browser clients. Token/JWT added in a later phase.
# ─────────────────────────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
}


# ─────────────────────────────────────────────────────────────────────────────
# Authentication Redirects
#
# LOGIN_URL        — where unauthenticated users are sent when @login_required
#                    intercepts a request.
# LOGIN_REDIRECT_URL — where users land after a successful login.
# LOGOUT_REDIRECT_URL — where users land after logout.
# ─────────────────────────────────────────────────────────────────────────────
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/dashboard/'
LOGOUT_REDIRECT_URL = '/login/'