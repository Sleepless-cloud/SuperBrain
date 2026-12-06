from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('knowledge', '0008_wrong_question')]

    operations = [
        migrations.AddField(
            model_name='generatedcontent', name='citations',
            field=models.JSONField(default=list, blank=True, verbose_name='引用来源快照'),
        ),
        migrations.AddField(
            model_name='generatedcontent', name='rag_metadata',
            field=models.JSONField(default=dict, blank=True, verbose_name='检索与核验结果'),
        ),
    ]
