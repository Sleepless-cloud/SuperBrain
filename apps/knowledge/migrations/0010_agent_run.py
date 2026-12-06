import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('knowledge', '0009_generatedcontent_citations')]

    operations = [
        migrations.CreateModel(
            name='AgentRun',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('task', models.CharField(max_length=20)),
                ('status', models.CharField(default='running', max_length=30)),
                ('document_ids', models.JSONField(default=list)),
                ('plan', models.JSONField(default=list)),
                ('steps', models.JSONField(default=list)),
                ('metrics', models.JSONField(default=dict)),
                ('trace', models.JSONField(default=dict)),
                ('error', models.JSONField(default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
            ],
            options={'ordering': ['-created_at']},
        ),
    ]
