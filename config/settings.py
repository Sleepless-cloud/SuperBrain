import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

from dotenv import load_dotenv
load_dotenv(BASE_DIR / '.env')

TIME_ZONE = 'Asia/Shanghai'
USE_TZ = False

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

SECRET_KEY = os.getenv('SECRET_KEY', 'django-insecure-knowledge-dev-key-change-in-production')
DEBUG = os.getenv('DEBUG', 'True').lower() in ('1', 'true', 'yes')
ALLOWED_HOSTS = ['*'] if DEBUG else os.getenv('ALLOWED_HOSTS', 'localhost').split(',')

MEDIA_ROOT = BASE_DIR / 'uploads'
MEDIA_URL = '/uploads/'

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'apps.knowledge',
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
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'data' / 'db.sqlite3',
        'OPTIONS': {'timeout': 30},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'zh-hans'
USE_I18N = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# LLM 提供商配置（OpenAI 兼容接口，通过 LLM_DEFAULT_PROVIDER 切换）
def _llm_provider(
    display_name: str,
    default_model: str,
    default_base: str,
    env_prefix: str,
) -> dict:
    return {
        'name': display_name,
        'model': os.getenv(f'{env_prefix}_MODEL', default_model),
        'api_base': os.getenv(f'{env_prefix}_API_BASE', default_base),
        'api_key': os.getenv(f'{env_prefix}_API_KEY', ''),
        'temperature': float(os.getenv(f'{env_prefix}_TEMPERATURE', os.getenv('LLM_TEMPERATURE', '0.7'))),
        'max_tokens': int(os.getenv(f'{env_prefix}_MAX_TOKENS', os.getenv('LLM_MAX_TOKENS', '4096'))),
    }


LLM_PROVIDERS = {
    'default_provider': os.getenv('LLM_DEFAULT_PROVIDER', 'zhipu'),
    'zhipu': _llm_provider(
        '智谱 AI',
        'glm-4-flash',
        'https://open.bigmodel.cn/api/paas/v4',
        'ZHIPU',
    ),
    'openai': _llm_provider(
        'OpenAI',
        'gpt-4o-mini',
        'https://api.openai.com/v1',
        'OPENAI',
    ),
    'deepseek': _llm_provider(
        'DeepSeek',
        'deepseek-chat',
        'https://api.deepseek.com',
        'DEEPSEEK',
    ),
    'qwen': _llm_provider(
        '通义千问',
        'qwen-plus',
        'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'QWEN',
    ),
    'gemini': _llm_provider(
        'Google Gemini',
        'gemini-2.0-flash',
        'https://generativelanguage.googleapis.com/v1beta/openai/',
        'GEMINI',
    ),
}

FILE_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024

# 单次调度的上限；RAG 子流程与规划共用模型调用预算。
AGENT_MAX_STEPS = int(os.getenv('AGENT_MAX_STEPS', '4'))
AGENT_MAX_LLM_CALLS = int(os.getenv('AGENT_MAX_LLM_CALLS', '24'))
AGENT_TIMEOUT_SECONDS = float(os.getenv('AGENT_TIMEOUT_SECONDS', '210'))

# 一键导入知识库路径（CircuitEval 人工智能导论 core）
IMPORT_KB_PATH = os.getenv(
    'IMPORT_KB_PATH',
    str(BASE_DIR.parent / 'CircuitEval-main/knowledge_base/人工智能/人工智能导论/core'),
)
