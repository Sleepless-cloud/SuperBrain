from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('knowledge', '0004_alter_generatedcontent_gen_type_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='document',
            name='optimize_cache',
            field=models.JSONField(blank=True, default=dict, verbose_name='优化诊断缓存'),
        ),
    ]
