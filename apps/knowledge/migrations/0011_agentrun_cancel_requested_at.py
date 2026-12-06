from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('knowledge', '0010_agent_run')]

    operations = [
        migrations.AddField(
            model_name='agentrun', name='cancel_requested_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
