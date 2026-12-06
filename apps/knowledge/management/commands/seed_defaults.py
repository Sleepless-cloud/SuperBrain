from django.core.management.base import BaseCommand

from apps.knowledge.models import Category
from apps.knowledge.services.category_service import ensure_category_setup

# 仅用于首次体验 / 演示，不会在 Docker 每次启动时自动创建
DEMO_CATEGORIES = [
    ('技术', '#0d9488', '编程、架构、工具等技术文档'),
    ('科研', '#6366f1', '论文、研究方法、实验记录'),
    ('产品', '#d97706', '需求、设计、产品规划'),
    ('学习笔记', '#0284c7', '课程笔记、概念总结'),
]


class Command(BaseCommand):
    help = 'Ensure system categories exist; use --demo to seed example categories once'

    def add_arguments(self, parser):
        parser.add_argument(
            '--demo',
            action='store_true',
            help='Create demo categories (技术/科研/产品/学习笔记) if missing',
        )

    def handle(self, *args, **options):
        ensure_category_setup()
        self.stdout.write(self.style.SUCCESS('System category "未分类" is ready.'))

        if not options['demo']:
            return

        created = 0
        for name, color, desc in DEMO_CATEGORIES:
            _, was_created = Category.objects.get_or_create(
                name=name,
                defaults={'color': color, 'description': desc},
            )
            if was_created:
                created += 1
        self.stdout.write(
            self.style.SUCCESS(f'Demo categories seeded ({created} new).')
        )
