from decouple import config
from decimal import Decimal
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# Paths
# BASE_DIR resolves to: PepkorBank/backend/
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent


# ─────────────────────────────────────────────────────────────────────────────
# Security
# ─────────────────────────────────────────────────────────────────────────────
SECRET_KEY = config('SECRET_KEY')
try:
    legacy_debug = config('DEBUG', default=True, cast=bool)
except ValueError:
    # The Windows toolchain can set DEBUG to a build configuration name.
    legacy_debug = False
DEBUG = config('PEPKORBANK_DEBUG', default=legacy_debug, cast=bool)
ALLOWED_HOSTS = [host.strip() for host in config(
    'ALLOWED_HOSTS', default='localhost,127.0.0.1,[::1]'
).split(',') if host.strip()]
SESSION_COOKIE_SECURE = config('PEPKORBANK_SECURE_COOKIES', default=not DEBUG, cast=bool)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_REFERRER_POLICY = 'same-origin'
EMAIL_BACKEND = 'django.core.mail.backends.' + {
    'console': 'console.EmailBackend', 'memory': 'locmem.EmailBackend', 'smtp': 'smtp.EmailBackend',
}[config('PEPKORBANK_EMAIL_BACKEND', default='console')]
EMAIL_HOST = config('PEPKORBANK_SMTP_HOST', default='localhost')
EMAIL_PORT = config('PEPKORBANK_SMTP_PORT', default=587, cast=int)
EMAIL_HOST_USER = config('PEPKORBANK_SMTP_USER', default='')
EMAIL_HOST_PASSWORD = config('PEPKORBANK_SMTP_PASSWORD', default='')
EMAIL_USE_TLS = config('PEPKORBANK_SMTP_TLS', default=False, cast=bool)
EMAIL_USE_SSL = config('PEPKORBANK_SMTP_SSL', default=False, cast=bool)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = config('PEPKORBANK_FROM_EMAIL',
                            default='PepkorBank Simulation <no-reply@pepkorbank.invalid>')
SMS_BACKEND = config('PEPKORBANK_SMS_BACKEND', default='console')
SMS_ACCOUNT_ID = config('PEPKORBANK_SMS_ACCOUNT_ID', default='')
SMS_AUTH_USER = config('PEPKORBANK_SMS_AUTH_USER', default='')
SMS_AUTH_SECRET = config('PEPKORBANK_SMS_AUTH_SECRET', default='')
SMS_SENDER = config('PEPKORBANK_SMS_SENDER', default='')
OTP_EXPIRY_SECONDS = config('PEPKORBANK_OTP_EXPIRY', default=300, cast=int)
OTP_ATTEMPTS = config('PEPKORBANK_OTP_ATTEMPTS', default=5, cast=int)
OTP_RESEND_SECONDS = config('PEPKORBANK_OTP_COOLDOWN', default=60, cast=int)
OTP_SEND_IP = config('PEPKORBANK_OTP_SEND_IP', default=20, cast=int)
OTP_SEND_CONTACT = config('PEPKORBANK_OTP_SEND_CONTACT', default=4, cast=int)
OTP_SEND_ACCOUNT = config('PEPKORBANK_OTP_SEND_ACCOUNT', default=8, cast=int)
OTP_VERIFY_IP = config('PEPKORBANK_OTP_VERIFY_IP', default=35, cast=int)
OTP_VERIFY_ACCOUNT = config('PEPKORBANK_OTP_VERIFY_ACCOUNT', default=12, cast=int)
SMS_DAILY_LIMIT = config('PEPKORBANK_SMS_DAILY_LIMIT', default=100, cast=int)
SMS_DAILY_PHONE = config('PEPKORBANK_SMS_DAILY_PHONE', default=6, cast=int)
SMS_DAILY_ACCOUNT = config('PEPKORBANK_SMS_DAILY_ACCOUNT', default=12, cast=int)
SAVINGS_ANNUAL_RATE = config('PEPKORBANK_SAVINGS_RATE', default='3.00', cast=Decimal)
FIXED_ANNUAL_RATE = config('PEPKORBANK_FIXED_RATE', default='5.00', cast=Decimal)
CARD_ENABLE_SIMULATOR = config('PEPKORBANK_CARD_SIMULATOR', default=DEBUG, cast=bool)
CARD_MAX_VIRTUAL = config('PEPKORBANK_CARD_MAX_VIRTUAL', default=5, cast=int)
CARD_MAX_PHYSICAL = config('PEPKORBANK_CARD_MAX_PHYSICAL', default=2, cast=int)
CARD_VALIDITY_YEARS = config('PEPKORBANK_CARD_VALIDITY_YEARS', default=3, cast=int)
TRUSTED_PROXY_NETWORKS = tuple(filter(None, map(str.strip, config(
    'PEPKORBANK_TRUSTED_PROXIES', default=''
).split(','))))
TOTP_ENCRYPTION_KEY = config('PEPKORBANK_TOTP_ENCRYPTION_KEY', default='')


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
    'users.session_security.SecuritySessionMiddleware',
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
        'OPTIONS': {'transaction_mode': 'IMMEDIATE', 'timeout': 10},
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
