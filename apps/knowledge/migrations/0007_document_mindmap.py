from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('knowledge', '0006_category_mindmap'),
    ]

    operations = [
        migrations.CreateModel(
            name='DocumentMindMap',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tree', models.JSONField(default=dict, verbose_name='导图树')),
                ('used_llm', models.BooleanField(default=False, verbose_name='是否使用 Agent')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('document', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='mind_map', to='knowledge.document', verbose_name='文档')),
            ],
            options={
                'verbose_name': '文档思维导图',
                'verbose_name_plural': '文档思维导图',
            },
        ),
    ]
