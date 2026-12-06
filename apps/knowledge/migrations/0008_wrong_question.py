from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('knowledge', '0007_document_mindmap'),
    ]

    operations = [
        migrations.CreateModel(
            name='WrongQuestion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('front', models.TextField(verbose_name='题目/问题')),
                ('back', models.TextField(verbose_name='答案')),
                ('explanation', models.TextField(blank=True, verbose_name='解析')),
                ('question_type', models.CharField(choices=[('choice', '选择题'), ('judge', '判断题'), ('short', '简答题'), ('calc', '计算题'), ('other', '其他')], default='other', max_length=20)),
                ('options', models.JSONField(blank=True, default=list, verbose_name='选项')),
                ('source_type', models.CharField(choices=[('memory_card', '记忆卡片'), ('generated', '内容生成'), ('exam', '出卷')], default='generated', max_length=20)),
                ('mastery', models.FloatField(default=0, verbose_name='掌握度')),
                ('ease_factor', models.FloatField(default=2.5)),
                ('interval_days', models.PositiveIntegerField(default=0)),
                ('repetitions', models.PositiveIntegerField(default=0)),
                ('ebbinghaus_stage', models.PositiveSmallIntegerField(default=0, verbose_name='复习阶段')),
                ('next_review_at', models.DateTimeField(verbose_name='下次复习')),
                ('last_review_at', models.DateTimeField(null=True, blank=True)),
                ('last_rating', models.CharField(blank=True, max_length=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('concept_card', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='wrong_questions', to='knowledge.conceptcard')),
                ('document', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='wrong_questions', to='knowledge.document')),
            ],
            options={
                'verbose_name': '错题',
                'verbose_name_plural': '错题本',
                'ordering': ['next_review_at', '-created_at'],
            },
        ),
    ]
