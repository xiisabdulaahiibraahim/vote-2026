"""
Django settings for Doorasho Online (Online Voting System).
"""
import os
from pathlib import Path
import environ
import dj_database_url
try:
    from celery.schedules import crontab
except ImportError:
    crontab = None

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    USE_SQLITE=(bool, False),
    USE_REDIS_CHANNELS=(bool, True),
    SECURE_HTTPS=(bool, False),
    SESSION_COOKIE_AGE=(int, 1800),
    BACKUP_RETENTION_DAYS=(int, 14),
)

env_file = BASE_DIR / '.env'
if env_file.exists():
    environ.Env.read_env(str(env_file))

IS_VERCEL = bool(os.environ.get('VERCEL') or os.environ.get('VERCEL_ENV'))

try:
    import daphne  # noqa: F401
    _HAS_DAPHNE = True
except ImportError:
    _HAS_DAPHNE = False

try:
    import channels  # noqa: F401
    _HAS_CHANNELS = True
except ImportError:
    _HAS_CHANNELS = False

SECRET_KEY = env('SECRET_KEY', default='django-insecure-change-me-in-production-vote-system-2026')
VOTE_HASH_SECRET = env('VOTE_HASH_SECRET', default=SECRET_KEY)
DEBUG = env('DEBUG', default=not IS_VERCEL)

ALLOWED_HOSTS = env.list(
    'ALLOWED_HOSTS',
    default=['localhost', '127.0.0.1', '.vercel.app', '*'],
)
if os.environ.get('VERCEL_URL') and os.environ['VERCEL_URL'] not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(os.environ['VERCEL_URL'])

CSRF_TRUSTED_ORIGINS = env.list(
    'CSRF_TRUSTED_ORIGINS',
    default=[
        'http://localhost',
        'http://127.0.0.1',
        'http://localhost:8000',
        'http://127.0.0.1:8000',
        'https://*.vercel.app',
    ],
)
if os.environ.get('VERCEL_URL'):
    _v_origin = f"https://{os.environ['VERCEL_URL']}"
    if _v_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_v_origin)

INSTALLED_APPS = [
    *(['daphne'] if (_HAS_DAPHNE and not IS_VERCEL) else []),
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    *(['channels'] if (_HAS_CHANNELS and not IS_VERCEL) else []),
    'core',
    'accounts',
    'voting',
    'dashboard',
    'api',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.middleware.LanguageMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.site_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# Database: Neon PostgreSQL (via DATABASE_URL) by default; USE_SQLITE=True only for local fallback
USE_SQLITE = env.bool('USE_SQLITE', default=False)
DATABASE_URL = env('DATABASE_URL', default='')

if DATABASE_URL and not USE_SQLITE:
    DATABASES = {
        'default': dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=0 if IS_VERCEL else 60,
            conn_health_checks=True,
            ssl_require=True,
        )
    }
elif USE_SQLITE:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
            'OPTIONS': {
                'timeout': 20,
            },
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': env('DB_NAME', default='neondb'),
            'USER': env('DB_USER', default='postgres'),
            'PASSWORD': env('DB_PASSWORD', default=''),
            'HOST': env('DB_HOST', default='localhost'),
            'PORT': env('DB_PORT', default='5432'),
            'CONN_MAX_AGE': 60,
            'OPTIONS': {
                'sslmode': env('DB_SSLMODE', default='require'),
            },
        }
    }

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Password & PIN Hashing: Argon2 primary, PBKDF2 fallback
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
]

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 6}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization & Timezone
# NOTE: Django 5.1 has no built-in 'so' locale files; Somali UI is handled by core/i18n.py.
LANGUAGE_CODE = 'en-us'
TIME_ZONE = env('TIME_ZONE', default='Africa/Mogadishu')
USE_I18N = True
USE_TZ = True

# Static & Media
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'
        if not DEBUG else 'django.contrib.staticfiles.storage.StaticFilesStorage',
    },
}
WHITENOISE_USE_FINDERS = True

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
MAX_CANDIDATE_IMAGE_SIZE = 3 * 1024 * 1024  # 3 MB

# Redis, Channels & Cache
REDIS_URL = env('REDIS_URL', default='redis://127.0.0.1:6379/0')
USE_REDIS_CHANNELS = env.bool('USE_REDIS_CHANNELS', default=False)


def _redis_available(url: str) -> bool:
    try:
        import redis
        client = redis.Redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5)
        client.ping()
        return True
    except Exception:
        return False


if USE_REDIS_CHANNELS and _redis_available(REDIS_URL):
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {
                'hosts': [REDIS_URL],
            },
        }
    }
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
        }
    }
else:
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels.layers.InMemoryChannelLayer',
        }
    }
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'doorasho-local-cache',
        }
    }

# Celery
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    'auto-close-expired-election': {
        'task': 'voting.tasks.auto_close_election_task',
        'schedule': 60.0,
    },
    'daily-database-backup': {
        'task': 'core.tasks.backup_database_task',
        'schedule': crontab(hour=2, minute=0) if crontab else 86400.0,
    },
}

# DRF
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.AllowAny',
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
}

# Security & Sessions
SESSION_COOKIE_AGE = env.int('SESSION_COOKIE_AGE', default=1800)
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'

SECURE_HTTPS = env.bool('SECURE_HTTPS', default=False)
if SECURE_HTTPS:
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Backups (Vercel filesystem is read-only outside /tmp)
BACKUP_DIR = Path('/tmp/backups') if IS_VERCEL else Path(env('BACKUP_DIR', default=str(BASE_DIR / 'backups')))
BACKUP_RETENTION_DAYS = env.int('BACKUP_RETENTION_DAYS', default=14)

LOGIN_URL = '/login/'
