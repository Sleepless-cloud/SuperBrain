import django.db.models.deletion
import django.utils.timezone
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('knowledge', '0011_agentrun_cancel_requested_at')]
    operations = [
        migrations.AddField(model_name='documentchunk', name='page_start', field=models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField(model_name='documentchunk', name='page_end', field=models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField(model_name='conceptcard', name='provenance', field=models.JSONField(blank=True, default=dict)),
        migrations.CreateModel(name='MemoryTrace', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('kind', models.CharField(default='concept', max_length=20)),
            ('context', models.TextField(blank=True)),
            ('source_url', models.URLField(blank=True, max_length=1000)),
            ('encountered_at', models.DateField()),
            ('cues', models.JSONField(blank=True, default=list)),
            ('structured', models.JSONField(blank=True, default=dict)),
            ('fingerprint', models.CharField(max_length=64, unique=True)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('document', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='memory_trace', to='knowledge.document')),
        ], options={'ordering': ['-encountered_at', '-created_at']}),
        migrations.CreateModel(name='PaperStudy', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('pages', models.JSONField(blank=True, default=list)),
            ('assets', models.JSONField(blank=True, default=list)),
            ('dossier', models.JSONField(blank=True, default=dict)),
            ('extraction', models.JSONField(blank=True, default=dict)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('document', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='paper_study', to='knowledge.document')),
        ]),
        migrations.CreateModel(name='BrainTask', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('kind', models.CharField(max_length=20)),
            ('payload', models.JSONField(default=dict)),
            ('result', models.JSONField(blank=True, default=dict)),
            ('attempt', models.PositiveIntegerField(default=1)),
            ('heartbeat_at', models.DateTimeField(auto_now_add=True)),
            ('run', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='brain_task', to='knowledge.agentrun')),
        ], options={'ordering': ['-run__created_at']}),
        migrations.CreateModel(name='RecallAttempt', fields=[
            ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ('answer', models.TextField(blank=True)),
            ('rating', models.CharField(max_length=10)),
            ('feedback', models.JSONField(blank=True, default=dict)),
            ('elapsed_ms', models.PositiveIntegerField(default=0)),
            ('previous_interval', models.PositiveIntegerField(default=0)),
            ('next_interval', models.PositiveIntegerField(default=0)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('card', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='recall_attempts', to='knowledge.conceptcard')),
        ], options={'ordering': ['-created_at']}),
    ]
