"""
Django settings for agenzia project.
"""

import os
from pathlib import Path
import dj_database_url

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-uy#$pv0*6(msa98a^&3a-0kn0h1#v8=pq+v%=4)e%8uh48x-1v')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DEBUG', 'False').lower() == 'true'

ALLOWED_HOSTS = os.environ.get('ALLOWED_HOSTS', '127.0.0.1,localhost,192.168.1.84').split(',') if os.environ.get('ALLOWED_HOSTS') else ['*']

# CSRF Settings per Railway
CSRF_TRUSTED_ORIGINS = os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if os.environ.get('CSRF_TRUSTED_ORIGINS') else []

# Notifiche Telegram
# Token del bot (unico per tutte le agenzie). Le chat sono configurate per agenzia
# nel campo Agenzia.telegram_chat_id. Se il token manca, le notifiche sono disattivate.
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_NOTIFICHE_ATTIVE = os.environ.get('TELEGRAM_NOTIFICHE_ATTIVE', 'True').lower() == 'true'
# Segreto del webhook Telegram: protegge l'endpoint che riceve i messaggi (es. comando "soglia").
TELEGRAM_WEBHOOK_SECRET = os.environ.get('TELEGRAM_WEBHOOK_SECRET', '')

# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'crispy_forms',
    'crispy_bootstrap5',
    'app',
    'valuebet',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',  # Per servire file statici su Railway
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # 'agenzia.middleware.AgenziaMiddleware',  # Temporaneamente disabilitato per debug
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'agenzia.urls'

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
                'app.context_processors.branding',
                'app.context_processors.giroconto',
                'app.context_processors.task_badge',
            ],
        },
    },
]

WSGI_APPLICATION = 'agenzia.wsgi.application'

# Database
# https://docs.djangoproject.com/en/4.0/ref/settings/#databases

# Database principale per modelli condivisi (User, Agenzia, ProfiloUtente, etc.)
DATABASES = {
    'default': dj_database_url.config(
        default=f'sqlite:///{BASE_DIR}/db.sqlite3',
        conn_max_age=600,
        conn_health_checks=True,
    ),
}

# Database per le agenzie - PostgreSQL su Railway
if os.environ.get('GOLDBET_DATABASE_URL'):
    DATABASES['goldbet_db'] = dj_database_url.parse(
        os.environ.get('GOLDBET_DATABASE_URL'),
        conn_max_age=600,
        conn_health_checks=True,
    )
else:
    # Database locale SQLite per sviluppo
    DATABASES['goldbet_db'] = {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db_goldbet.sqlite3',
    }

if os.environ.get('BETTER_DATABASE_URL'):
    DATABASES['better_db'] = dj_database_url.parse(
        os.environ.get('BETTER_DATABASE_URL'),
        conn_max_age=600,
        conn_health_checks=True,
    )
else:
    # Database locale SQLite per sviluppo
    DATABASES['better_db'] = {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db_better.sqlite3',
    }

if os.environ.get('PLANET_DATABASE_URL'):
    DATABASES['planet_db'] = dj_database_url.parse(
        os.environ.get('PLANET_DATABASE_URL'),
        conn_max_age=600,
        conn_health_checks=True,
    )
else:
    # Database locale SQLite per sviluppo
    DATABASES['planet_db'] = {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db_planet.sqlite3',
    }

if os.environ.get('BETTER_RAVANUSA_DATABASE_URL'):
    DATABASES['better_ravanusa_db'] = dj_database_url.parse(
        os.environ.get('BETTER_RAVANUSA_DATABASE_URL'),
        conn_max_age=600,
        conn_health_checks=True,
    )
else:
    # Database locale SQLite per sviluppo
    DATABASES['better_ravanusa_db'] = {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db_better_ravanusa.sqlite3',
    }

# Niente router automatico - gestiamo manualmente il database routing.
# Unica eccezione: le tabelle di Valuebet stanno solo nel database principale (per le altre app il router non decide).
DATABASE_ROUTERS = ['valuebet.router.SoloPrincipale']

# Valuebet: chiave con cui il server Valuebet manda i dati (stessa di VALUEBET_WEB_CHIAVE nel suo .env).
# Senza chiave il sito non accetta nulla. VALUEBET_UTENTI: nomi utente ammessi (vuoto = tutti i superuser).
VALUEBET_CHIAVE = os.environ.get('VALUEBET_CHIAVE', '')
VALUEBET_UTENTI = [u.strip() for u in os.environ.get('VALUEBET_UTENTI', '').split(',') if u.strip()]

# Password validation
# https://docs.djangoproject.com/en/4.0/ref/settings/#auth-password-validators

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

# Internationalization
# https://docs.djangoproject.com/en/4.0/topics/i18n/

LANGUAGE_CODE = 'it-it'

TIME_ZONE = 'Europe/Rome'

USE_I18N = True

USE_TZ = True

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/4.0/howto/static-files/

STATIC_URL = 'static/'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]

# Per Railway deployment
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Default primary key field type
# https://docs.djangoproject.com/en/4.0/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Crispy Forms
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = 'bootstrap5'

# Login/Logout
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/accounts/login/'
LOGIN_URL = '/accounts/login/'

# Logging configuration for Railway
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.db.backends': {
            'handlers': ['console'],
            # Mai loggare le singole query SQL: in produzione inonderebbe i log
            # (limite Railway 500 log/sec) anche con DEBUG=True.
            'level': 'WARNING',
            'propagate': False,
        },
    },
}