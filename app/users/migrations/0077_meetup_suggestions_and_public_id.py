import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import users.models


def backfill_public_ids_and_suggestions(apps, schema_editor):
    using = schema_editor.connection.alias
    events = apps.get_model('users', 'MeetupEvent').objects.using(using)
    for event in events.filter(public_id__isnull=True).iterator():
        public_id = users.models.meetup_public_id()
        while events.filter(public_id=public_id).exists():
            public_id = users.models.meetup_public_id()
        events.filter(pk=event.pk).update(public_id=public_id)

    assignments = apps.get_model('users', 'MeetupAssignment').objects.using(using)
    suggestions = apps.get_model('users', 'MeetupSuggestion').objects.using(using)
    for assignment in assignments.order_by('assigned_at').iterator():
        suggestions.update_or_create(
            user_id=assignment.user_id,
            event_id=assignment.event_id,
            defaults={'suggested_at': assignment.assigned_at},
        )


class Migration(migrations.Migration):
    dependencies = [
        ('users', '0076_meetup_event_management'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='meetupevent',
            name='public_id',
            field=models.CharField(editable=False, max_length=9, null=True, unique=True),
        ),
        migrations.CreateModel(
            name='MeetupSuggestion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('suggested_at', models.DateTimeField()),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.meetupevent')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(fields=('user', 'event'), name='unique_meetup_suggestion'),
                ],
            },
        ),
        migrations.RunPython(backfill_public_ids_and_suggestions, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='meetupevent',
            name='public_id',
            field=models.CharField(default=users.models.meetup_public_id, editable=False, max_length=9, unique=True),
        ),
    ]
