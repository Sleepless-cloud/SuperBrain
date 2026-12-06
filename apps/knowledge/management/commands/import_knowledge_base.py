from pathlib import Path

from django.core.management.base import BaseCommand

from apps.knowledge.services.import_service import DEFAULT_IMPORT_DIRS, import_knowledge_base


class Command(BaseCommand):
    help = '导入 CircuitEval knowledge_base 下的人工智能/电子信息/计算机/数学基础知识'

    def add_arguments(self, parser):
        parser.add_argument('--root', type=str, default='', help='knowledge_base 根目录路径')
        parser.add_argument(
            '--dirs',
            type=str,
            default='',
            help='逗号分隔的顶级目录名，默认: 人工智能,电子信息,计算机,数学基础',
        )
        parser.add_argument('--reindex', action='store_true', help='覆盖已存在的同名文档')

    def handle(self, *args, **options):
        try:
            root = Path(options['root']) if options['root'] else None
            dirs = [d.strip() for d in options['dirs'].split(',') if d.strip()] or None
            result = import_knowledge_base(source_root=root, top_dirs=dirs, reindex=options['reindex'])
            self.stdout.write(self.style.SUCCESS(
                f"导入完成: 新建 {result['created']}，更新 {result['updated']}，"
                f"跳过 {result['skipped']}，共扫描 {result['total_files']} 个文件"
            ))
            self.stdout.write(f"来源: {result['path']}")
            self.stdout.write(f"目录: {', '.join(result['dirs'])}")
        except Exception as e:
            self.stderr.write(self.style.ERROR(str(e)))
