from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('users', '0075_meetup_optional_group')]

    operations = [
        migrations.AddField(
            model_name='meetupevent',
            name='title',
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name='meetupevent',
            name='archived',
            field=models.BooleanField(default=False, null=True),
        ),
        migrations.AddField(
            model_name='meetupevent',
            name='moved_at',
            field=models.DateTimeField(null=True),
        ),
    ]
