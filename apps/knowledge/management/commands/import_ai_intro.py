from django.core.management.base import BaseCommand

from apps.knowledge.services.import_service import import_ai_intro_core


class Command(BaseCommand):
    help = '一键导入 CircuitEval 人工智能导论 core 知识库'

    def add_arguments(self, parser):
        parser.add_argument('--path', type=str, default='', help='自定义导入目录路径')
        parser.add_argument('--reindex', action='store_true', help='覆盖已存在的同名文档')

    def handle(self, *args, **options):
        try:
            from pathlib import Path
            custom = Path(options['path']) if options['path'] else None
            result = import_ai_intro_core(source_path=custom, reindex=options['reindex'])
            self.stdout.write(self.style.SUCCESS(
                f"导入完成: 新建 {result['created']}，更新 {result['updated']}，"
                f"跳过 {result['skipped']}，共 {result['total_files']} 个文件"
            ))
            self.stdout.write(f"目标文件夹: {result['folder_path']} (id={result['folder_id']})")
        except Exception as e:
            self.stderr.write(self.style.ERROR(str(e)))
