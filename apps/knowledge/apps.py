from django.apps import AppConfig


class KnowledgeConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.knowledge'
    verbose_name = '个人知识库'

    def ready(self):
        try:
            from apps.knowledge.services.category_service import ensure_category_setup
            ensure_category_setup()
        except Exception:
            pass
