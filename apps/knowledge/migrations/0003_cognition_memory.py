from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


class Migration(migrations.Migration):

    dependencies = [
        ('knowledge', '0002_folder_document_extensions'),
    ]

    operations = [
        migrations.AddField(
            model_name='knowledgelink',
            name='bridge_concept',
            field=models.CharField(blank=True, max_length=100, verbose_name='桥梁概念'),
        ),
        migrations.AddField(
            model_name='knowledgelink',
            name='explanation',
            field=models.TextField(blank=True, verbose_name='联系说明'),
        ),
        migrations.AlterField(
            model_name='knowledgelink',
            name='link_type',
            field=models.CharField(
                choices=[
                    ('prerequisite', '前置知识'),
                    ('application', '应用延伸'),
                    ('contrast', '对比辨析'),
                    ('extension', '概念扩展'),
                    ('related', '主题相关'),
                    ('reference', '引用'),
                    ('similar', '相似'),
                    ('parent', '上级'),
                ],
                default='related',
                max_length=20,
            ),
        ),
        migrations.CreateModel(
            name='ConceptCard',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('concept', models.CharField(max_length=120, verbose_name='核心概念')),
                ('front', models.TextField(verbose_name='问题/提示')),
                ('back', models.TextField(verbose_name='答案/要点')),
                ('difficulty', models.PositiveSmallIntegerField(default=3, verbose_name='难度')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('document', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='concept_cards', to='knowledge.document')),
            ],
            options={
                'verbose_name': '概念卡片',
                'verbose_name_plural': '概念卡片',
                'ordering': ['document', 'id'],
            },
        ),
        migrations.CreateModel(
            name='MemoryReview',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('mastery', models.FloatField(default=0, verbose_name='掌握度')),
                ('ease_factor', models.FloatField(default=2.5)),
                ('interval_days', models.PositiveIntegerField(default=0)),
                ('repetitions', models.PositiveIntegerField(default=0)),
                ('next_review_at', models.DateTimeField(default=timezone.now, verbose_name='下次复习')),
                ('last_review_at', models.DateTimeField(blank=True, null=True)),
                ('last_rating', models.CharField(blank=True, choices=[('again', '重来'), ('hard', '困难'), ('good', '良好'), ('easy', '简单')], max_length=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('card', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='review', to='knowledge.conceptcard')),
            ],
            options={
                'verbose_name': '记忆复习',
                'verbose_name_plural': '记忆复习',
                'ordering': ['next_review_at'],
            },
        ),
    ]
